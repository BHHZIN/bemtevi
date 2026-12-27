"""Offline checks for the embedded card. Optionally run this module with Playwright and Edge."""

import os
from pathlib import Path

import pytest

from bemtevi import __version__
from bemtevi.app_ui import BEMTEVI_APP_HTML

HOST = """<!doctype html><body style="margin:0"><script>
let state = {ok:true,mode:"guide",engine:"hermes",busy:false,target:"desktop",phase:"idle",detail:"PRIVATE"};
let nextError = false, calls=[], theme = 'dark', block = false;
addEventListener("message", event => {
  const {method,id,params} = event.data;
  let result;
  if (method === "ui/initialize") {
    result = {protocolVersion:params.protocolVersion,hostContext:{theme}};
  } else if (method === "tools/call") {
    calls.push(params);
    if (block) return;
    let action=params.arguments.action;
    if (action === "stop") state.busy=false;
    if (action === "show") state.ok=true;
    let payload = JSON.stringify(action === "status" ? state : {ok:true,detail:"PRIVATE"});
    result = nextError ? {isError:true,content:[{type:"text",text:"PRIVATE"}]} :
      {structuredContent:{result:payload},content:[{type:"text",text:payload}]};
    nextError = false;
  } else return;
  event.source.postMessage({jsonrpc:"2.0",id,result}, "https://app.test");
});
</script>
<iframe src="https://app.test/" style="border:none;width:100%;height:750px"></iframe>"""


def test_embedded_card_is_self_contained_and_versioned():
    assert f'version:"{__version__}"' in BEMTEVI_APP_HTML
    assert "prefers-reduced-motion" in BEMTEVI_APP_HTML
    assert "prefers-color-scheme" in BEMTEVI_APP_HTML
    assert "innerHTML" not in BEMTEVI_APP_HTML and "http" not in BEMTEVI_APP_HTML
    assert "bemtevi_stop" not in BEMTEVI_APP_HTML
    assert "ui/notifications/size-changed" in BEMTEVI_APP_HTML


def test_browser_host():
    playwright = pytest.importorskip("playwright.sync_api")
    with playwright.sync_playwright() as api:
        channel = os.getenv("MCP_BROWSER_CHANNEL")
        if not channel and not Path(api.chromium.executable_path).is_file():
            pytest.skip("Install Chromium or set MCP_BROWSER_CHANNEL to an installed browser")
        browser = api.chromium.launch(channel=channel, headless=True)
        page = browser.new_page(viewport={"width": 540, "height": 780}, reduced_motion="reduce")
        page.set_default_navigation_timeout(15000)
        page.set_default_timeout(3500)
        page.route(
            "**/*",
            lambda route: route.fulfill(
                content_type="text/html; charset=utf-8",
                body=HOST if route.request.url == "https://host.test/" else BEMTEVI_APP_HTML,
            ),
        )
        page.goto("https://host.test/")
        app = page.frame(url="https://app.test/")
        assert app
        check = playwright.expect
        check(app.locator("#activity")).to_have_text("Disponível")
        check(app.locator("#mode")).to_have_text("Guia")
        check(app.locator("#engine")).to_have_text("Hermes")
        panel = app.locator("main")

        def capture(name):
            check(panel).to_have_attribute("aria-busy", "false")
            assert "PRIVATE" not in panel.inner_text()
            assert app.evaluate("document.documentElement.scrollWidth <= innerWidth")
            if path := os.getenv("MCP_CAPTURE_DIR"):
                panel.screenshot(path=Path(path) / f"{name}.png")

        check(app.locator("#target")).to_have_text("Área de trabalho")
        capture("dark")
        app.locator("#new").press("Enter")
        check(app.locator("#cancel")).to_be_focused()
        check(app.locator("#open")).to_be_disabled()
        page.keyboard.press("Tab")
        check(app.locator("#continue")).to_be_focused()
        capture("confirm")
        page.keyboard.press("Escape")
        check(app.locator("#new")).to_be_focused()
        assert page.evaluate("calls.length") == 1
        app.locator("#new").click()
        app.locator("#continue").click()
        check(app.locator("#notice")).to_have_text("Nova conversa solicitada.")
        assert page.evaluate("calls.map(p=>p.arguments.action)") == ["status", "new", "show", "status"]
        page.evaluate("""() => {
          state.phase="running"; state.target="window";
          state.busy=true; state.mode="review"; state.engine="claude-code";
          frames[0].postMessage({jsonrpc:"2.0",method:"ui/notifications/host-context-changed",
                                 params:{theme:"light"}}, "https://app.test");
        }""")
        app.locator("#refresh").click()
        check(app.locator("#stop")).to_be_visible()
        check(app.locator("#new")).to_be_hidden()
        check(app.locator("html")).to_have_attribute("data-theme", "light")
        check(app.locator("#target")).to_have_text("Janela vinculada")
        check(app.locator("#activity")).to_have_text("Em execução")
        capture("light")
        page.set_viewport_size({"width": 320, "height": 780})
        capture("narrow")
        for phase, expected in (("paused", "Em pausa"), ("confirming", "Aguardando confirmação")):
            page.evaluate("phase => {state.phase=phase;state.target='secondary'}", phase)
            app.locator("#refresh").press("Enter")
            check(app.locator("#activity")).to_have_text(expected)
            check(app.locator("#target")).to_have_text("Segunda tela")
            check(app.locator("#stop")).to_be_enabled()
            capture(phase)
        app.locator("#stop").press("Space")
        check(app.locator("#activity")).to_have_text("Disponível")
        page.evaluate("state.ok=false")
        app.locator("#refresh").click()
        check(app.locator("#open")).to_have_text("Abrir barra")
        capture("undetected")
        app.locator("#open").click()
        check(app.locator("#activity")).to_have_text("Disponível")
        page.evaluate("nextError=true")
        app.locator("#refresh").click()
        check(app.locator("#retry")).to_be_visible()
        capture("disconnected")
        page.evaluate("state.engine='PRIVATE';state.mode='PRIVATE';state.phase=state.target='PRIVATE'")
        app.locator("#retry").click()
        check(app.locator("#mode")).to_have_text("—")
        check(app.locator("#engine")).to_have_text("—")
        check(app.locator("#target")).to_have_text("Não informado")
        check(app.locator("#activity")).to_have_text("Disponível")
        capture("unknown")
        check(app.locator("#open")).to_be_enabled()
        assert page.evaluate(
            "calls.every(p=>p.name==='bemtevi_popup' && Object.keys(p.arguments).length===1)"
        )
        page.emulate_media(color_scheme="dark")
        page.evaluate("""() => {
          state.target="desktop"; state.phase="failed"; state.engine="claude-code"; state.mode="auto";
          frames[0].postMessage({jsonrpc:"2.0",method:"ui/notifications/host-context-changed",
                                 params:{theme:"system"}}, "https://app.test");
        }""")
        app.locator("#refresh").click()
        check(app.locator("#activity")).to_have_text("Falha na tarefa")
        check(panel).to_have_css("background-color", "rgb(29, 32, 39)")
        for scale in (1, 1.25, 1.5, 2):
            page.set_viewport_size({"width": int(480 / scale), "height": 780})
            capture(f"system-{scale}")
        page.evaluate("block=true")
        app.locator("#refresh").click()
        app.evaluate("""() => {
          for (const origin of ["https://other.test", "https://host.test"]) {
            for (let id=1;id<50;id++) dispatchEvent(new MessageEvent("message", {
              origin,source:origin==="https://host.test" ? window : window.parent,
              data:{jsonrpc:"2.0",id,result:{isError:true}}}));
          }
        }""")
        check(panel).to_have_attribute("aria-busy", "true")
        check(app.locator("#open")).to_be_disabled()
        browser.close()
