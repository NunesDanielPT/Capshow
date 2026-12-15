// Pretend cards for the tests (built only with CAPDECK_FAKE, never shipped).
// Each connector runs at its own frame rate and writes what would leave it to the folder CAPDECK_DUMP.
struct FakeCard { const char *name, *model; int64_t id; bool in, out, external, internal, group; };
static const FakeCard FAKES[] = {
    {"DeckLink Duo (1)", "DeckLink Duo 2", 1001, true, true, true, true, true},
    {"DeckLink Duo (2)", "DeckLink Duo 2", 1002, true, true, false, false, true},
    {"UltraStudio Monitor 3G", "UltraStudio Monitor 3G", 1003, false, true, false, false, false},
    {"UltraStudio Recorder 3G", "UltraStudio Recorder 3G", 1004, true, false, false, false, false},
};
static std::atomic<int> fake_frames{0};  // must be 0 at the end: nothing leaks

template <class I> struct Com : I {
    std::atomic<ULONG> refs{1};
    virtual ~Com() {}
    HRESULT STDMETHODCALLTYPE QueryInterface(REFIID, void** p) override { *p = nullptr; return E_NOINTERFACE; }
    ULONG STDMETHODCALLTYPE AddRef() override { return ++refs; }
    ULONG STDMETHODCALLTYPE Release() override { ULONG n = --refs; if (!n) delete this; return n; }
};
#define H HRESULT STDMETHODCALLTYPE

struct FakeFrame : Com<IDeckLinkMutableVideoFrame> {
    long w, h, row; BMDPixelFormat fmt; Bytes b;
    FakeFrame(long w, long h, long row, BMDPixelFormat f) : w(w), h(h), row(row), fmt(f), b((size_t)row * h, 0x55) { fake_frames++; }
    ~FakeFrame() { fake_frames--; }
    long STDMETHODCALLTYPE GetWidth() override { return w; }
    long STDMETHODCALLTYPE GetHeight() override { return h; }
    long STDMETHODCALLTYPE GetRowBytes() override { return row; }
    BMDPixelFormat STDMETHODCALLTYPE GetPixelFormat() override { return fmt; }
    BMDFrameFlags STDMETHODCALLTYPE GetFlags() override { return bmdFrameFlagDefault; }
    H GetBytes(void** p) override { *p = b.data(); return S_OK; }
    H GetTimecode(BMDTimecodeFormat, IDeckLinkTimecode**) override { return E_NOTIMPL; }
    H GetAncillaryData(IDeckLinkVideoFrameAncillary**) override { return E_NOTIMPL; }
    H SetFlags(BMDFrameFlags) override { return S_OK; }
    H SetTimecode(BMDTimecodeFormat, IDeckLinkTimecode*) override { return S_OK; }
    H SetTimecodeFromComponents(BMDTimecodeFormat, unsigned char, unsigned char, unsigned char, unsigned char, BMDTimecodeFlags) override { return S_OK; }
    H SetAncillaryData(IDeckLinkVideoFrameAncillary*) override { return S_OK; }
    H SetTimecodeUserBits(BMDTimecodeFormat, BMDTimecodeUserBits) override { return S_OK; }
};

struct FakeMode : Com<IDeckLinkDisplayMode> {
    BMDDisplayMode m; long w, h; BMDTimeValue d = 1000; BMDTimeScale s;
    FakeMode(BMDDisplayMode m) : m(m) {
        char c[3] = {(char)((uint32_t)m >> 8), (char)m, 0};
        int fps = atoi(c);
        bool uhd = (char)((uint32_t)m >> 24) == '4', hd720 = (char)((uint32_t)m >> 24) == 'h', i = (char)((uint32_t)m >> 16) == 'i';
        w = uhd ? 3840 : hd720 ? 1280 : 1920, h = uhd ? 2160 : hd720 ? 720 : 1080;
        if (fps % 10 == 9) d = 1001, fps++;
        s = (i ? fps / 2 : fps) * 1000;
    }
    H GetName(BSTR*) override { return E_NOTIMPL; }
    BMDDisplayMode STDMETHODCALLTYPE GetDisplayMode() override { return m; }
    long STDMETHODCALLTYPE GetWidth() override { return w; }
    long STDMETHODCALLTYPE GetHeight() override { return h; }
    H GetFrameRate(BMDTimeValue* a, BMDTimeScale* b) override { *a = d, *b = s; return S_OK; }
    BMDFieldDominance STDMETHODCALLTYPE GetFieldDominance() override { return (BMDFieldDominance)0; }
    BMDDisplayModeFlags STDMETHODCALLTYPE GetFlags() override { return (BMDDisplayModeFlags)0; }
};

struct FakeCardOf {  // shared state of one connector
    const FakeCard& c; std::atomic<int> keyer{0}; std::atomic<bool> grouped{false};
};
static FakeCardOf fake_state[] = {{FAKES[0]}, {FAKES[1]}, {FAKES[2]}, {FAKES[3]}};

struct FakeOutput;
static std::mutex fake_lock;
static std::vector<FakeOutput*> fake_group;

struct FakeOutput : Com<IDeckLinkOutput> {
    int k; BMDDisplayMode mode = (BMDDisplayMode)0; bool with_group = false, sound = false;
    IDeckLinkVideoOutputCallback* cb = nullptr;
    struct Due { IDeckLinkVideoFrame* f; BMDTimeValue t; };
    std::mutex lock; std::deque<Due> q; std::vector<int32_t> pcm; int64_t pcm_at = 0, pcm_gaps = 0;
    std::atomic<bool> run{false}; std::thread clock; string changes; IDeckLinkVideoFrame* last = nullptr; int64_t shown = 0, empty = 0;
    FakeOutput(int k) : k(k) {}
    H DoesSupportVideoMode(BMDVideoConnection, BMDDisplayMode m, BMDPixelFormat, BMDVideoOutputConversionMode, BMDSupportedVideoModeFlags f, BMDDisplayMode*, BOOL* ok) override {
        bool uhd = (char)((uint32_t)m >> 24) == '4';
        *ok = !uhd && (!(f & bmdSupportedVideoModeKeying) || FAKES[k].external);
        return S_OK;
    }
    H GetDisplayMode(BMDDisplayMode m, IDeckLinkDisplayMode** p) override { *p = new FakeMode(m); return S_OK; }
    H GetDisplayModeIterator(IDeckLinkDisplayModeIterator**) override { return E_NOTIMPL; }
    H SetScreenPreviewCallback(IDeckLinkScreenPreviewCallback*) override { return S_OK; }
    H EnableVideoOutput(BMDDisplayMode m, BMDVideoOutputFlags f) override {
        const char* busy = getenv("CAPDECK_BUSY");
        if (busy && atoi(busy) == FAKES[k].id) return E_ACCESSDENIED;
        mode = m, with_group = f & bmdVideoOutputSynchronizeToPlaybackGroup;
        if (with_group && !fake_state[k].grouped) return E_INVALIDARG;
        if (with_group) { std::lock_guard<std::mutex> g(fake_lock); fake_group.push_back(this); }
        return S_OK;
    }
    H DisableVideoOutput() override { save(); return S_OK; }
    H SetVideoOutputFrameMemoryAllocator(IDeckLinkMemoryAllocator*) override { return S_OK; }
    H CreateVideoFrame(int w, int h, int row, BMDPixelFormat f, BMDFrameFlags, IDeckLinkMutableVideoFrame** p) override { *p = new FakeFrame(w, h, row, f); return S_OK; }
    H CreateAncillaryData(BMDPixelFormat, IDeckLinkVideoFrameAncillary**) override { return E_NOTIMPL; }
    H DisplayVideoFrameSync(IDeckLinkVideoFrame*) override { return E_NOTIMPL; }
    H ScheduleVideoFrame(IDeckLinkVideoFrame* f, BMDTimeValue t, BMDTimeValue, BMDTimeScale) override { f->AddRef(); std::lock_guard<std::mutex> g(lock); q.push_back({f, t}); return S_OK; }
    H SetScheduledFrameCompletionCallback(IDeckLinkVideoOutputCallback* c) override { cb = c; return S_OK; }
    H GetBufferedVideoFrameCount(unsigned int* n) override { *n = (unsigned)q.size(); return S_OK; }
    H EnableAudioOutput(BMDAudioSampleRate, BMDAudioSampleType, unsigned int, BMDAudioOutputStreamType) override { sound = true; return S_OK; }
    H DisableAudioOutput() override { return S_OK; }
    H WriteAudioSamplesSync(void*, unsigned int, unsigned int*) override { return E_NOTIMPL; }
    H BeginAudioPreroll() override { return S_OK; }
    H EndAudioPreroll() override { return S_OK; }
    H ScheduleAudioSamples(void* b, unsigned int n, BMDTimeValue t, BMDTimeScale, unsigned int* wrote) override {
        std::lock_guard<std::mutex> g(lock);
        if (t != pcm_at) pcm_gaps++;
        pcm_at = t + n;
        pcm.insert(pcm.end(), (int32_t*)b, (int32_t*)b + n * 2);
        *wrote = n;
        return S_OK;
    }
    H GetBufferedAudioSampleFrameCount(unsigned int* n) override { *n = 0; return S_OK; }
    H FlushBufferedAudioSamples() override { return S_OK; }
    H SetAudioCallback(IDeckLinkAudioOutputCallback*) override { return S_OK; }
    void start() {
        if (run.exchange(true)) return;
        clock = std::thread([this] {
            FakeMode m(mode);
            auto t0 = std::chrono::steady_clock::now();
            for (int64_t n = 0; run; n++) {
                std::this_thread::sleep_until(t0 + std::chrono::nanoseconds(n * 1000000000 * m.d / m.s));
                Due d{nullptr, 0};
                { std::lock_guard<std::mutex> g(lock); if (!q.empty()) d = q.front(), q.pop_front(); }
                if (!d.f) { empty++; continue; }
                shown++;
                if (d.f != last) {  // a new picture: note in which frame, and keep it if there is something in it
                    changes += (changes.empty() ? "" : ",") + std::to_string((long long)(d.t / m.d));
                    if (last) last->Release();
                    last = d.f, last->AddRef();
                    keep((FakeFrame*)d.f);
                }
                if (cb) cb->ScheduledFrameCompleted(d.f, bmdOutputFrameCompleted);
                d.f->Release();
            }
        });
    }
    string path(const char* what) { const char* d = getenv("CAPDECK_DUMP"); return d ? string(d) + "/" + std::to_string((long long)FAKES[k].id) + what : ""; }
    void keep(FakeFrame* f) {
        bool ink = false;
        for (size_t i = 4; i < f->b.size() && !ink; i++) ink = f->b[i] != f->b[i % 4];
        if (ink) put(path(".raw"), f->b.data(), f->b.size());
    }
    static void put(const string& p, const void* b, size_t n) { if (p.empty()) return; FILE* o = fopen(p.c_str(), "wb"); if (o) { fwrite(b, 1, n, o); fclose(o); } }
    H StartScheduledPlayback(BMDTimeValue, BMDTimeScale, double) override {
        if (!with_group) { start(); return S_OK; }
        std::lock_guard<std::mutex> g(fake_lock);
        for (auto o : fake_group) o->start();
        return S_OK;
    }
    H StopScheduledPlayback(BMDTimeValue, BMDTimeValue*, BMDTimeScale) override {
        run = false;
        if (clock.joinable()) clock.join();
        std::lock_guard<std::mutex> g(lock);
        for (auto& d : q) d.f->Release();
        q.clear();
        if (last) last->Release(), last = nullptr;
        return S_OK;
    }
    void save() {
        put(path(".pcm"), pcm.data(), pcm.size() * 4);
        string j = "{\"keyer\":" + std::to_string(fake_state[k].keyer.load()) + ",\"shown\":" + std::to_string((long long)shown) + ",\"empty\":" + std::to_string((long long)empty) +
                   ",\"group\":" + (with_group ? "true" : "false") + ",\"gaps\":" + std::to_string((long long)pcm_gaps) + ",\"changes\":[" + changes + "]}";
        put(path(".json"), j.data(), j.size());
    }
    H IsScheduledPlaybackRunning(BOOL* b) override { *b = run; return S_OK; }
    H GetScheduledStreamTime(BMDTimeScale, BMDTimeValue*, double*) override { return E_NOTIMPL; }
    H GetReferenceStatus(BMDReferenceStatus* r) override { *r = bmdReferenceLocked; return S_OK; }
    H GetHardwareReferenceClock(BMDTimeScale, BMDTimeValue*, BMDTimeValue*, BMDTimeValue*) override { return E_NOTIMPL; }
    H GetFrameCompletionReferenceTimestamp(IDeckLinkVideoFrame*, BMDTimeScale, BMDTimeValue*) override { return E_NOTIMPL; }
};

struct FakeKeyer : Com<IDeckLinkKeyer> {
    int k;
    FakeKeyer(int k) : k(k) {}
    H Enable(BOOL ext) override { fake_state[k].keyer = ext ? 1 : 2; return S_OK; }
    H SetLevel(unsigned char) override { return S_OK; }
    H RampUp(unsigned int) override { return S_OK; }
    H RampDown(unsigned int) override { return S_OK; }
    H Disable() override { return S_OK; }
};
struct FakeAttributes : Com<IDeckLinkProfileAttributes> {
    int k;
    FakeAttributes(int k) : k(k) {}
    H GetFlag(BMDDeckLinkAttributeID a, BOOL* v) override {
        const FakeCard& c = FAKES[k];
        *v = a == BMDDeckLinkSupportsExternalKeying ? c.external : a == BMDDeckLinkSupportsInternalKeying ? c.internal : a == BMDDeckLinkSupportsSynchronizeToPlaybackGroup ? c.group : false;
        return S_OK;
    }
    H GetInt(BMDDeckLinkAttributeID a, LONGLONG* v) override {
        const FakeCard& c = FAKES[k];
        if (a == BMDDeckLinkPersistentID) *v = c.id;
        else if (a == BMDDeckLinkVideoIOSupport) *v = (c.in ? bmdDeviceSupportsCapture : 0) | (c.out ? bmdDeviceSupportsPlayback : 0);
        else if (a == BMDDeckLinkDuplex) *v = bmdDuplexHalf;
        else return E_INVALIDARG;
        return S_OK;
    }
    H GetFloat(BMDDeckLinkAttributeID, double*) override { return E_NOTIMPL; }
    H GetString(BMDDeckLinkAttributeID, BSTR*) override { return E_NOTIMPL; }
};
struct FakeConfig : Com<IDeckLinkConfiguration> {
    int k;
    FakeConfig(int k) : k(k) {}
    H SetFlag(BMDDeckLinkConfigurationID, BOOL) override { return S_OK; }
    H GetFlag(BMDDeckLinkConfigurationID, BOOL*) override { return E_NOTIMPL; }
    H SetInt(BMDDeckLinkConfigurationID a, LONGLONG) override { if (a == bmdDeckLinkConfigPlaybackGroup) fake_state[k].grouped = true; return S_OK; }
    H GetInt(BMDDeckLinkConfigurationID, LONGLONG*) override { return E_NOTIMPL; }
    H SetFloat(BMDDeckLinkConfigurationID, double) override { return S_OK; }
    H GetFloat(BMDDeckLinkConfigurationID, double*) override { return E_NOTIMPL; }
    H SetString(BMDDeckLinkConfigurationID, BSTR) override { return S_OK; }
    H GetString(BMDDeckLinkConfigurationID, BSTR*) override { return E_NOTIMPL; }
    H WriteConfigurationToPreferences() override { return E_FAIL; }
};
static BSTR fake_text(const char* s) { wchar_t w[99]; MultiByteToWideChar(CP_UTF8, 0, s, -1, w, 99); return SysAllocString(w); }
struct FakeDeck : Com<IDeckLink> {
    int k;
    FakeDeck(int k) : k(k) {}
    H GetModelName(BSTR* b) override { *b = fake_text(FAKES[k].model); return S_OK; }
    H GetDisplayName(BSTR* b) override { *b = fake_text(FAKES[k].name); return S_OK; }
    H QueryInterface(REFIID i, void** p) override {
        if (i == IID_IDeckLinkProfileAttributes) *p = new FakeAttributes(k);
        else if (i == IID_IDeckLinkConfiguration) *p = new FakeConfig(k);
        else if (i == IID_IDeckLinkOutput && FAKES[k].out) *p = new FakeOutput(k);
        else if (i == IID_IDeckLinkKeyer && FAKES[k].external) *p = new FakeKeyer(k);
        else { *p = nullptr; return E_NOINTERFACE; }
        return S_OK;
    }
};
struct FakeIterator : Com<IDeckLinkIterator> {
    int k = 0;
    H Next(IDeckLink** p) override { if (k == 4) { *p = nullptr; return S_FALSE; } *p = new FakeDeck(k++); return S_OK; }
};
static IDeckLinkIterator* cards() { const char* n = getenv("CAPDECK_NONE"); return n && *n ? nullptr : new FakeIterator; }
#undef H
