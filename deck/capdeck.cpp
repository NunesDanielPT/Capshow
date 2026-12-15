// capdeck.exe: CAPSHOW's Blackmagic output.
//
//   capdeck list
//   capdeck play --fill ID [--key ID | --way external|internal|chroma] --mode Hp50 [--color 00B140] [--audio 1]
//
// The card sets the pace. CAPSHOW only sends what changes, on stdin, as [type][uint32 size][data]:
//   P  int32 top, int32 height, then RGBA rows (straight alpha) as wide as the mode. Height 0 clears.
//   A  stereo 48 kHz float sound
// State comes out on stdout, one JSON object per line. Closing stdin ends the output.
//
// Built from the DeckLink SDK 12 interfaces (decklink-sdk), which current drivers still answer to.
#define NOMINMAX
#include <windows.h>
#include <objbase.h>
#include <oleauto.h>
#include <fcntl.h>
#include <io.h>
#include <algorithm>
#include <atomic>
#include <chrono>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <deque>
#include <map>
#include <memory>
#include <mutex>
#include <string>
#include <thread>
#include <vector>
#include "DeckLinkAPI_h.h"

using std::string;
typedef std::vector<uint8_t> Bytes;
template <class T> static void drop(T*& p) { if (p) { p->Release(); p = nullptr; } }

static std::mutex say_lock;
static void say(const string& json) {
    std::lock_guard<std::mutex> g(say_lock);
    fputs((json + "\n").c_str(), stdout);
    fflush(stdout);
}
static string quoted(const string& s) {
    string o = "\"";
    for (unsigned char c : s) {
        if (c == '"' || c == '\\') o += '\\', o += c;
        else if (c >= 0x20) o += c;
    }
    return o + "\"";
}
static string text(BSTR b) {
    if (!b) return "";
    int n = WideCharToMultiByte(CP_UTF8, 0, b, -1, nullptr, 0, nullptr, nullptr);
    string s(n > 0 ? n - 1 : 0, 0);
    if (n > 1) WideCharToMultiByte(CP_UTF8, 0, b, -1, &s[0], n, nullptr, nullptr);
    SysFreeString(b);
    return s;
}
static string yes(bool b) { return b ? "true" : "false"; }

static IDeckLinkIterator* cards();
#ifdef CAPDECK_FAKE
#include "fake.h"
#else
static IDeckLinkIterator* cards() {
    IDeckLinkIterator* it = nullptr;
    CoCreateInstance(CLSID_CDeckLinkIterator, nullptr, CLSCTX_ALL, IID_IDeckLinkIterator, (void**)&it);
    return it;
}
#endif

static const char* MODES[] = {"Hi50", "Hp50", "Hp25", "Hi59", "Hp59", "Hp60", "Hp29", "Hp30", "hp50", "hp59", "hp60", "4k25", "4k29", "4k30", "4k50", "4k59", "4k60"};
static BMDDisplayMode code(const string& s) {
    return s.size() == 4 ? (BMDDisplayMode)((uint32_t)(uint8_t)s[0] << 24 | (uint32_t)(uint8_t)s[1] << 16 | (uint32_t)(uint8_t)s[2] << 8 | (uint8_t)s[3]) : (BMDDisplayMode)0;
}

struct Card {
    string id, name, model;
    bool out = false, in = false, external = false, internal = false, active = true, group = false;
};
static Card about(IDeckLink* dl) {
    Card c;
    BSTR b = nullptr;
    if (SUCCEEDED(dl->GetDisplayName(&b))) c.name = text(b);
    b = nullptr;
    if (SUCCEEDED(dl->GetModelName(&b))) c.model = text(b);
    c.id = c.name;
    IDeckLinkProfileAttributes* a = nullptr;
    if (SUCCEEDED(dl->QueryInterface(IID_IDeckLinkProfileAttributes, (void**)&a)) && a) {
        LONGLONG v = 0;
        BOOL f = FALSE;
        if (a->GetInt(BMDDeckLinkPersistentID, &v) == S_OK) c.id = std::to_string(v);
        if (a->GetInt(BMDDeckLinkVideoIOSupport, &v) == S_OK) c.in = v & bmdDeviceSupportsCapture, c.out = v & bmdDeviceSupportsPlayback;
        if (a->GetInt(BMDDeckLinkDuplex, &v) == S_OK) c.active = v != bmdDuplexInactive;
        c.external = a->GetFlag(BMDDeckLinkSupportsExternalKeying, &f) == S_OK && f;
        f = FALSE;
        c.internal = a->GetFlag(BMDDeckLinkSupportsInternalKeying, &f) == S_OK && f;
        f = FALSE;
        c.group = a->GetFlag(BMDDeckLinkSupportsSynchronizeToPlaybackGroup, &f) == S_OK && f;
        drop(a);
    }
    return c;
}

static int list() {
    IDeckLinkIterator* it = cards();
    if (!it) { say("{\"driver\":false,\"cards\":[]}"); return 0; }
    string all;
    IDeckLink* dl = nullptr;
    while (it->Next(&dl) == S_OK) {
        Card c = about(dl);
        string modes;
        IDeckLinkOutput* o = nullptr;
        if (c.out && SUCCEEDED(dl->QueryInterface(IID_IDeckLinkOutput, (void**)&o)) && o) {
            for (const char* m : MODES) {
                BOOL ok = FALSE;
                if (o->DoesSupportVideoMode(bmdVideoConnectionUnspecified, code(m), bmdFormat8BitYUV, bmdNoVideoOutputConversion, bmdSupportedVideoModeDefault, nullptr, &ok) == S_OK && ok)
                    modes += string(modes.empty() ? "" : ",") + "\"" + m + "\"";
            }
            drop(o);
        }
        all += string(all.empty() ? "" : ",") + "{\"id\":" + quoted(c.id) + ",\"name\":" + quoted(c.name) + ",\"model\":" + quoted(c.model) + ",\"out\":" + yes(c.out) +
               ",\"in\":" + yes(c.in) + ",\"external\":" + yes(c.external) + ",\"internal\":" + yes(c.internal) + ",\"active\":" + yes(c.active) + ",\"modes\":[" + modes + "]}";
        drop(dl);
    }
    drop(it);
    say("{\"driver\":true,\"cards\":[" + all + "]}");
    return 0;
}

// ---------- pictures ----------
enum Role { FILL, KEY, CHROMA, KEYER };

static int tint[3];  // chroma colour, R G B

struct Yuv { uint8_t y; int cb, cr; };
static inline Yuv yuv(int r, int g, int b) {  // full range RGB to video range Rec. 709
    float y = 0.2126f * r + 0.7152f * g + 0.0722f * b;
    const float c = 224.f / 255.f;
    return {(uint8_t)(16.5f + y * 219.f / 255.f), (int)(128.5f + (b - y) / 1.8556f * c), (int)(128.5f + (r - y) / 1.5748f * c)};
}
static inline Yuv seen(const uint8_t* p, Role role) {
    int a = p[3];
    if (role == KEY) return {(uint8_t)(16.5f + a * 219.f / 255.f), 128, 128};
    int c[3];
    for (int i = 0; i < 3; i++) c[i] = (p[i] * a + (role == CHROMA ? tint[i] * (255 - a) : 0) + 127) / 255;
    return yuv(c[0], c[1], c[2]);
}

/// The whole picture for one connector. `rows` covers lines top to top+height, the rest is empty.
static void paint(uint8_t* to, long stride, long w, long h, const uint8_t* rows, long top, long height, Role role) {
    static const uint8_t none[4] = {0, 0, 0, 0};
    for (long y = 0; y < h; y++) {
        uint8_t* d = to + y * stride;
        const uint8_t* s = y >= top && y < top + height ? rows + (y - top) * w * 4 : nullptr;
        if (role == KEYER) {
            if (!s) { memset(d, 0, w * 4); continue; }
            for (long x = 0; x < w; x++, s += 4, d += 4) {
                int a = s[3];
                d[0] = (uint8_t)((s[2] * a + 127) / 255), d[1] = (uint8_t)((s[1] * a + 127) / 255), d[2] = (uint8_t)((s[0] * a + 127) / 255), d[3] = (uint8_t)a;
            }
            continue;
        }
        if (!s) {
            Yuv e = seen(none, role);
            for (long x = 0; x < w; x += 2, d += 4) d[0] = (uint8_t)e.cb, d[1] = e.y, d[2] = (uint8_t)e.cr, d[3] = e.y;
            continue;
        }
        Yuv e = seen(none, role);
        for (long x = 0; x < w; x += 2, s += 8, d += 4) {
            Yuv l = s[3] ? seen(s, role) : e, r = s[7] ? seen(s + 4, role) : e;
            d[0] = (uint8_t)((l.cb + r.cb) / 2), d[1] = l.y, d[2] = (uint8_t)((l.cr + r.cr) / 2), d[3] = r.y;
        }
    }
}

/// One caption picture, ready for every connector in use.
struct Picture {
    std::vector<IDeckLinkMutableVideoFrame*> frames;
    ~Picture() { for (auto& f : frames) drop(f); }
};
typedef std::shared_ptr<Picture> Shown;

// ---------- playing ----------
struct Player;
struct Connector : IDeckLinkVideoOutputCallback {
    Player* all;
    size_t place;
    Role role;
    Card card;
    IDeckLink* dl = nullptr;
    IDeckLinkOutput* out = nullptr;
    IDeckLinkKeyer* keyer = nullptr;
    IDeckLinkConfiguration* config = nullptr;
    int64_t next = 0;
    std::atomic<int64_t> done{0}, late{0};
    bool sound = false;

    Connector(Player* p, size_t n, Role r) : all(p), place(n), role(r) {}
    HRESULT STDMETHODCALLTYPE QueryInterface(REFIID iid, void** p) override {
        if (iid == IID_IUnknown || iid == IID_IDeckLinkVideoOutputCallback) { *p = this; return S_OK; }
        *p = nullptr;
        return E_NOINTERFACE;
    }
    // Lives as long as the program.
    ULONG STDMETHODCALLTYPE AddRef() override { return 2; }
    ULONG STDMETHODCALLTYPE Release() override { return 1; }
    HRESULT STDMETHODCALLTYPE ScheduledPlaybackHasStopped() override { return S_OK; }
    HRESULT STDMETHODCALLTYPE ScheduledFrameCompleted(IDeckLinkVideoFrame*, BMDOutputFrameCompletionResult how) override;
    void schedule();
};

struct Player {
    std::vector<std::unique_ptr<Connector>> to;
    long w = 0, h = 0;
    BMDTimeValue step = 0;
    BMDTimeScale scale = 0;
    std::mutex lock;
    Shown now;
    std::map<int64_t, Shown> plan;  // frame number -> picture, so fill and key always change together
    std::deque<float> sound;
    bool sounding = false;
    std::atomic<bool> ending{false};

    Shown at(int64_t n) {
        std::lock_guard<std::mutex> g(lock);
        auto& p = plan[n];
        if (!p) p = now;
        while (!plan.empty() && plan.begin()->first < n - 100) plan.erase(plan.begin());
        return p;
    }
    int64_t samples(int64_t n) { return n * 48000 * step / scale; }
    void hear(std::vector<int32_t>& into) {
        std::lock_guard<std::mutex> g(lock);
        // Steady sound with clocks that never quite agree: start with 60 ms in hand, drop if it piles up.
        if (sound.size() > 2 * 12000) sound.erase(sound.begin(), sound.end() - 2 * 2880);
        if (!sounding && sound.size() < 2 * 2880) return;
        sounding = sound.size() >= into.size();
        size_t n = std::min(into.size(), sound.size());
        for (size_t i = 0; i < n; i++) into[i] = (int32_t)(std::max(-1.f, std::min(1.f, sound[i])) * 2147483520.f);
        sound.erase(sound.begin(), sound.begin() + n);
    }
    bool show(const uint8_t* rows, long top, long height) {
        auto p = std::make_shared<Picture>();
        for (auto& c : to) {
            IDeckLinkMutableVideoFrame* f = nullptr;
            bool rgb = c->role == KEYER;
            void* b = nullptr;
            if (FAILED(c->out->CreateVideoFrame(w, h, w * (rgb ? 4 : 2), rgb ? bmdFormat8BitBGRA : bmdFormat8BitYUV, bmdFrameFlagDefault, &f)) || !f) return false;
            p->frames.push_back(f);
            if (FAILED(f->GetBytes(&b)) || !b) return false;
            paint((uint8_t*)b, f->GetRowBytes(), w, h, rows, top, height, c->role);
        }
        std::lock_guard<std::mutex> g(lock);
        now = p;
        return true;
    }
};

void Connector::schedule() {
    int64_t n = next++;
    Shown p = all->at(n);
    out->ScheduleVideoFrame(p->frames[place], n * all->step, all->step, all->scale);
    if (sound) {
        int64_t from = all->samples(n);
        std::vector<int32_t> a((size_t)(all->samples(n + 1) - from) * 2, 0);
        all->hear(a);
        unsigned int wrote = 0;
        out->ScheduleAudioSamples(a.data(), (unsigned)(a.size() / 2), from, 48000, &wrote);
    }
}
HRESULT STDMETHODCALLTYPE Connector::ScheduledFrameCompleted(IDeckLinkVideoFrame*, BMDOutputFrameCompletionResult how) {
    done++;
    if (all->ending || how == bmdOutputFrameFlushed) return S_OK;
    if (how == bmdOutputFrameDisplayedLate || how == bmdOutputFrameDropped) late++, next++;  // catch up
    schedule();
    return S_OK;
}

static int fail(const char* why, const string& what = "") {
    say(string("{\"event\":\"error\",\"why\":\"") + why + "\",\"what\":" + quoted(what) + "}");
    return 2;
}

static bool full(void* p, size_t n) { return fread(p, 1, n, stdin) == n; }

static int play(std::map<string, string>& a) {
    Player all;
    string way = a["way"], key = a["key"], color = a.count("color") ? a["color"] : "00B140";
    long rgb = strtol(color.c_str(), nullptr, 16);
    tint[0] = rgb >> 16 & 255, tint[1] = rgb >> 8 & 255, tint[2] = rgb & 255;
    std::vector<std::pair<string, Role>> want;
    if (!key.empty()) want = {{a["fill"], FILL}, {key, KEY}};
    else want = {{a["fill"], way == "chroma" ? CHROMA : KEYER}};

    IDeckLinkIterator* it = cards();
    if (!it) return fail("driver");
    IDeckLink* dl = nullptr;
    std::map<string, IDeckLink*> found;
    while (it->Next(&dl) == S_OK) {
        string id = about(dl).id;
        if (found.count(id)) drop(dl); else found[id] = dl;
    }
    drop(it);
    bool group = want.size() > 1;
    for (auto& x : want) {
        if (!found.count(x.first)) return fail("gone", x.first);
        auto c = std::unique_ptr<Connector>(new Connector(&all, all.to.size(), x.second));
        c->dl = found[x.first];
        c->card = about(c->dl);
        group = group && c->card.group;
        if (FAILED(c->dl->QueryInterface(IID_IDeckLinkOutput, (void**)&c->out)) || !c->out || !c->card.out) return fail("output", c->card.name);
        all.to.push_back(std::move(c));
    }
    BMDDisplayMode mode = code(a["mode"]);
    IDeckLinkDisplayMode* dm = nullptr;
    if (FAILED(all.to[0]->out->GetDisplayMode(mode, &dm)) || !dm) return fail("mode", all.to[0]->card.name);
    all.w = dm->GetWidth(), all.h = dm->GetHeight();
    dm->GetFrameRate(&all.step, &all.scale);
    drop(dm);

    int rc = 0;
    size_t opened = 0;
    for (auto& c : all.to) {
        bool keyer = c->role == KEYER;
        BOOL ok = FALSE;
        if (c->out->DoesSupportVideoMode(bmdVideoConnectionUnspecified, mode, keyer ? bmdFormat8BitBGRA : bmdFormat8BitYUV, bmdNoVideoOutputConversion,
                                         keyer ? bmdSupportedVideoModeKeying : bmdSupportedVideoModeDefault, nullptr, &ok) != S_OK || !ok) { rc = fail(keyer ? "keymode" : "mode", c->card.name); break; }
        if (group && SUCCEEDED(c->dl->QueryInterface(IID_IDeckLinkConfiguration, (void**)&c->config)) && c->config)
            c->config->SetInt(bmdDeckLinkConfigPlaybackGroup, 7);  // not written to the card's own settings
        HRESULT hr = c->out->EnableVideoOutput(mode, group ? bmdVideoOutputSynchronizeToPlaybackGroup : bmdVideoOutputFlagDefault);
        if (FAILED(hr)) { rc = fail("busy", c->card.name); break; }
        opened++;
        if (keyer) {
            bool outside = way != "internal";
            if (FAILED(c->dl->QueryInterface(IID_IDeckLinkKeyer, (void**)&c->keyer)) || !c->keyer || FAILED(c->keyer->Enable(outside))) { rc = fail("keyer", c->card.name); break; }
            c->keyer->SetLevel(255);
        }
        c->sound = c == all.to[0] && a["audio"] == "1" && SUCCEEDED(c->out->EnableAudioOutput(bmdAudioSampleRate48kHz, bmdAudioSampleType32bitInteger, 2, bmdAudioOutputStreamTimestamped));
        c->out->SetScheduledFrameCompletionCallback(c.get());
    }
    std::atomic<bool> quit{false};
    std::thread watch;
    if (!rc && !all.show(nullptr, 0, 0)) rc = fail("output", all.to[0]->card.name);
    if (!rc) {
        for (auto& c : all.to) {
            if (c->sound) c->out->BeginAudioPreroll();
            for (int i = 0; i < 4; i++) c->schedule();
            if (c->sound) c->out->EndAudioPreroll();
        }
        // In a playback group the first start moves them all.
        for (auto& c : all.to)
            if (FAILED(c->out->StartScheduledPlayback(0, all.scale, 1.0)) && !(group && c != all.to[0])) { rc = fail("output", c->card.name); break; }
    }
    if (!rc) {
        BMDReferenceStatus ref = (BMDReferenceStatus)0;
        auto state = [&](const char* event) {
            all.to[0]->out->GetReferenceStatus(&ref);
            int64_t late = 0;
            for (auto& c : all.to) late += c->late;
            say(string("{\"event\":\"") + event + "\",\"w\":" + std::to_string(all.w) + ",\"h\":" + std::to_string(all.h) + ",\"together\":" + yes(all.to.size() == 1 || group) +
                ",\"sound\":" + yes(all.to[0]->sound) + ",\"reference\":" + yes(ref & bmdReferenceLocked) + ",\"frames\":" + std::to_string((long long)all.to[0]->done) + ",\"late\":" + std::to_string((long long)late) + "}");
        };
        state("ready");
        watch = std::thread([&] {
            std::vector<int64_t> was(all.to.size(), -1);
            for (int i = 1; !quit; i++) {
                Sleep(100);
                if (i % 30) continue;
                state("going");
                for (size_t k = 0; k < all.to.size(); k++) {
                    int64_t n = all.to[k]->done;
                    if (n == was[k]) { fail("stopped", all.to[k]->card.name); ExitProcess(3); }  // unplugged: CAPSHOW opens it again
                    was[k] = n;
                }
            }
        });
        Bytes data;
        uint8_t head[5];
        while (full(head, 5)) {
            uint32_t n;
            memcpy(&n, head + 1, 4);
            if (n > 64u << 20) break;
            data.resize(n);
            if (n && !full(data.data(), n)) break;
            if (head[0] == 'P' && n >= 8) {
                int32_t top, height;
                memcpy(&top, data.data(), 4), memcpy(&height, data.data() + 4, 4);
                if (height < 0 || n != 8 + (size_t)height * all.w * 4) { fail("size"); break; }
                all.show(data.data() + 8, top, height);
            } else if (head[0] == 'A' && all.to[0]->sound) {
                const float* f = (const float*)data.data();
                std::lock_guard<std::mutex> g(all.lock);
                all.sound.insert(all.sound.end(), f, f + n / 4);
            }
        }
        quit = true;
        watch.join();
    }
    all.ending = true;
    for (size_t i = 0; i < opened; i++) {
        auto& c = all.to[i];
        c->out->StopScheduledPlayback(0, nullptr, 0);
        c->out->SetScheduledFrameCompletionCallback(nullptr);
        if (c->sound) c->out->DisableAudioOutput();
        if (c->keyer) c->keyer->Disable();
        c->out->DisableVideoOutput();
    }
    { std::lock_guard<std::mutex> g(all.lock); all.plan.clear(); all.now.reset(); }
    for (auto& c : all.to) { drop(c->keyer); drop(c->config); drop(c->out); }
    for (auto& x : found) drop(x.second);
    if (!rc) say("{\"event\":\"closed\"}");
    return rc;
}

int main(int argc, char** argv) {
    _setmode(_fileno(stdin), _O_BINARY);
    // The output must not wait for the engines, which can use every core.
    SetPriorityClass(GetCurrentProcess(), HIGH_PRIORITY_CLASS);
    std::map<string, string> a;
    for (int i = 2; i + 1 < argc; i += 2) if (!strncmp(argv[i], "--", 2)) a[argv[i] + 2] = argv[i + 1];
    CoInitializeEx(nullptr, COINIT_MULTITHREADED);
    string what = argc > 1 ? argv[1] : "";
    int rc = what == "list" ? list() : what == "play" ? play(a) : 1;
    fflush(stdout);
    ExitProcess(rc);
}
