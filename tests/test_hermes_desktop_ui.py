"""Exercise the plain ESM entry point with a synthetic Hermes Desktop host."""

import shutil
import subprocess
from pathlib import Path

import pytest

PLUGIN = Path(__file__).parents[1] / "src/bemtevi/resources/plugins/hermes/bemtevi/desktop/plugin.js"


@pytest.mark.skipif(not shutil.which("node"), reason="Node is needed for the Hermes Desktop mock")
def test_hermes_desktop_launcher(tmp_path):
    for package in ("@hermes/plugin-sdk", "react"):
        directory = tmp_path / "node_modules" / package
        directory.mkdir(parents=True)
        exports = '{".":"./index.js","./jsx-runtime":"./runtime.js"}'
        (directory / "package.json").write_text('{"type":"module","exports":' + exports + "}")
    (tmp_path / "node_modules/@hermes/plugin-sdk/index.js").write_text("""
        export const PALETTE_AREA = 'palette'
        export const haptic = () => {}
        export const host = {
            state: {cwd:{get:()=>'/PRIVATE'},profile:{get:()=>{throw Error('profile read')}}},
            notify: notice => globalThis.notices.push(notice),
        }
    """)
    (tmp_path / "node_modules/react/index.js").write_text("""
        export const useState = initial => [initial, () => {}]
        export const useSyncExternalStore = (subscribe, snapshot) => snapshot()
    """)
    (tmp_path / "node_modules/react/runtime.js").write_text("""
        export const jsx = (type, props) => typeof type==='function' ? type(props) : {type,...props}
        export const jsxs = jsx
    """)
    shutil.copyfile(PLUGIN, tmp_path / "plugin.mjs")
    script = """
        import assert from 'node:assert/strict'
        import plugin from './plugin.mjs'
        const slots=[], calls=[]
        let resolve, reject, unlock
        globalThis.notices=[]
        globalThis.setTimeout = fn => { unlock=fn }
        plugin.register({
            register: slot => slots.push(slot),
            rest: (path,options) => {
                calls.push({path,options})
                return new Promise((ok,fail)=>{resolve=ok;reject=fail})
            }
        })
        assert.deepEqual(slots.map(s=>s.area),['statusBar.right','palette'])
        const [chip,palette]=slots
        assert.equal(palette.data.id,'bemtevi.open')
        const button=chip.render()
        assert.equal(button.type,'button')
        assert.ok(button['aria-label'].includes('bemtevi'))
        assert.equal(button.children[0].type,'svg')
        assert.ok(button.children[0]['aria-hidden'])
        const first = button.onClick()
        button.onClick()
        palette.data.run()
        assert.equal(calls.length,1)
        assert.equal(calls[0].path,'/open')
        assert.equal(calls[0].options.method,'POST')
        assert.deepEqual(calls[0].options.body,{cwd:'/PRIVATE'})
        assert.equal(chip.render()['aria-disabled'],true)
        resolve({ok:true,hermes_home:'PRIVATE'})
        await first
        assert.equal(notices[0].kind,'success')
        assert.ok(notices[0].message.includes('solicitada'))
        button.onClick()
        assert.equal(calls.length,1)
        unlock()
        for(const result of [null,{}, {ok:false,error:'PRIVATE'}, {ok:'true'}, new Error('PRIVATE')]) {
            const attempt = palette.data.run()
            if(result instanceof Error) reject(result)
            else resolve(result)
            await attempt
            assert.equal(notices.at(-1).kind,'error')
            assert.equal(chip.render()['aria-busy'],false)
        }
        assert.equal(calls.length,6)
        assert.ok(!JSON.stringify(notices).includes('PRIVATE'))
    """
    subprocess.run(["node", "--input-type=module", "-e", script], cwd=tmp_path, check=True, timeout=10)
