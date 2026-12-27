# Live engine

<a id="english"></a>

Bind a window with `Alt+2`, select **⋯ → Live with window video** and review the application and window ID. Check for sensitive information first. Enabling Live alone starts with text input, window sharing off and the microphone off. Mic and window sharing require separate actions. Provider consent is required. Image and audio inputs may incur charges.

The client sends JPEG images of the approved window while actions run. Its local sampling limit is eight frames per second. The adapter limits outbound traffic to two images per second for Gemini and Qwen, and one for the enabled OpenAI models (`gpt-realtime`, `gpt-realtime-mini` and `gpt-realtime-2.1`). Qwen waits for audio. Only offline protocol tests were run for these providers.

When speech interrupts a running batch, the executor drops remaining actions and requires a fresh observation. A local audio energy detector can also react to noise. Inspect partial effects before continuing. **Stop** ends the session. Bound sessions participate in the [agent queue](agent-center.md#english).

## Offline demo and configuration

The Live provider requires its own consent. OpenAI uses OPENAI_API_KEY, Gemini uses GEMINI_API_KEY or GOOGLE_API_KEY, and Qwen uses DASHSCOPE_API_KEY. The RC12 installer bundles Live audio and WebSocket support. Source installations can use the live extra. Use the fake provider with no network or microphone to test. Provider adapters are tested against a local WebSocket server. Images and transcripts sent to providers are subject to their retention terms.

```powershell
bemtevi popup --engine live --model fake:demo --fake --mute --no-listen
# Type in the popup: "make a callout" or "what is on the screen"
```

```toml
[realtime]
model = "gemini:gemini-live-2.5-flash-native-audio"
voice = ""          # empty = provider default voice (Gemini Zephyr, OpenAI marin, Qwen Tina)
send_screen = true  # send frames when supported
screen_fps = 1.0
screen_width = 768

[providers.gemini]
# realtime_url = "wss://..."

[providers.qwen]
# realtime_url = "wss://dashscope.aliyuncs.com/api-ws/v1/realtime"  # China region
```

```powershell
bemtevi consent --yes --spec "gemini:gemini-live-2.5-flash-native-audio"
```

```powershell
bemtevi popup --engine live --model fake:demo --fake     # offline
bemtevi popup --engine live                              # uses realtime.model
bemtevi popup --engine live --model openai:gpt-realtime
bemtevi popup                                            # then select Live in the expanded bar
```
