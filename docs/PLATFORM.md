# Sending to an event platform

What CAPSHOW 0.6.0 or later sends, and what a platform must do to receive it. `tests/platform_in.py` is a small working example.

## Address and key

Each room has one address and one key, for example `https://events.example.com/api/rooms/auditorium`. The user pastes both in Settings, Outputs, Event platform.

- CAPSHOW always calls out. Nothing connects to the venue.
- Every request carries `Authorization: Bearer KEY`. Answer 401 for a wrong key and 404 for a room that does not exist: the app shows each in words.
- `https` is required, except for private network addresses.
- One CAPSHOW per room and target language.

## Captions: WebSocket at `ADDRESS/capshow`

JSON text messages. Ignore any `t` you don't know: new ones may appear.

First, CAPSHOW says `{"t":"hello","v":1,"app":"CAPSHOW","version":"0.6.0"}`. Within 8 seconds the platform answers:

```json
{"t": "welcome", "v": 1, "name": "Auditorium"}
```

| Optional in `welcome` | Use |
|---|---|
| `name` | Shown to the operator |
| `whip` | Address for the sound, if it is not `ADDRESS/whip`. May be on another server |
| `whipFloor` | Address for the floor: the original sound, apart from the translation. Same key and server rules |
| `whipKey` | Key for that address. The room's key is never sent to a different server |
| `ice` | List of `{"urls", "username", "credential"}`: STUN or TURN servers |

### From CAPSHOW

| Message | Meaning |
|---|---|
| `{"t":"session","live":true,"id","event","lang","target","start"}` | A session is on. `target` is empty when not translating |
| `{"t":"session","live":false,...}` | Nothing live, or it ended |
| `{"t":"live","session","id","at","lang","text"}` | Phrase `id` as it is being said. Replaces the previous text of the same `id` |
| `{"t":"phrase","session","id","at","end","lang","text"}` | Phrase finished |
| `{"t":"phrase",...,"tr","to"}` | The same phrase again, now with its translation and language |
| `{"t":"clear"}` | Empty the caption box. The transcript stays |
| `{"t":"show","on":false}` | The operator hid the captions. Show nothing until `on` is true |

`at`, `end` and `start` are ISO 8601 with time zone. **`session` + `id` identifies a phrase**: after a reconnection, up to 300 phrases are sent again, so update instead of adding.

### From the platform

| Message | Meaning |
|---|---|
| `{"t":"people","n":120}` | How many are following, shown to the operator |
| `{"t":"error","text":"..."}` | Shown to the operator. CAPSHOW then retries |

## Sound on the same WebSocket (0.7.0 or later)

The simplest way: nothing else to install and no ports to open. If `welcome` has `"sound": "ws"`, CAPSHOW sends binary messages on the same connection:

| Byte 0 | The rest |
|---|---|
| `1` floor, `0` translation | One Opus packet: 48 kHz, mono, 60 ms, about 40 kbit/s |

- About 17 messages a second for each sound. There is no sequence number: the connection already keeps the order.
- The floor is never lowered while the translator speaks. Without an artificial voice in CAPSHOW, no translation is sent.
- If the operator picks a single sound (translator, input, or both mixed), it goes as translation.
- `"sound": "ws"` takes priority over `whip` and `whipFloor`.

## Or sound by WebRTC: WHIP at `ADDRESS/whip`

Standard WebRTC ingest (WHIP, RFC 9725): `POST` with the SDP offer, `201` with the answer and a `Location`, `DELETE` on that address at the end. Opus, 48 kHz stereo, send only. No trickle ICE.

- It starts after `welcome` and only while the Platform channel is on in the desk.
- **Two sounds (0.6.1 or later):** if `welcome` has `whipFloor`, CAPSHOW opens two sessions. `whip` carries only the translation and `whipFloor` only the floor, never lowered while the translator speaks.
- On the phone, compare the chosen language with `lang` of the last `session`: if they match play the floor, otherwise the translation. `lang` can change during the event, so decide again on every `session`.
- Without `whipFloor`, only the translation is sent, to `whip`.
- The operator can instead send a single sound to `whip`: translator, input, or both mixed.
- The media server needs a public address and an open UDP port. Some venues block UDP: offer a TURN server over TCP or TLS in `ice`.

## Delay

Sound should not wait for anything on the platform side. If the room also shows a YouTube video, that video runs several seconds late: show captions and translated sound live, beside it, or hold them back by the same amount using `at`.
