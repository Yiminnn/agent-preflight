// Exercise the released bridge and actual Python hook with a local shell fixture.
import { apply } from '@deepseek-ai/dsh-hooks-claude-code'
import { spawnSync } from 'node:child_process'
import { mkdtempSync, writeFileSync, rmSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import assert from 'node:assert/strict'

const pluginRoot = process.cwd()
const tmp = mkdtempSync(join(tmpdir(), 'sd-test-'))
const events = {}
const ctx = {
  effect() {}, on(name, handler) { events[name] = handler },
  logger: { warn(msg) { if (!msg.includes("systemMessage")) console.warn(msg) } },
  shell: {
    resolve: request => request,
    execute: req => ({ result() {
      const p = spawnSync('bash', ['-c', req.command], {cwd:tmp, input:req.stdin, encoding:'utf8',
        env:{...process.env,...req.env,SILENT_DEVIATION_DATA:tmp+'-logs'}})
      return {exitCode:p.status,stdout:{text:p.stdout},stderr:{text:p.stderr}}
    } })
  }
}
try {
  apply(ctx, {configPath:join(pluginRoot,'hooks/dsh.json'),pluginRoot,projectDir:tmp})
  const pre = events['tools/pre-execute'], post = events['tools/post-execute']
  const next = () => ({kind:'allow'})
  const set = policy => writeFileSync(join(tmp,'silent-deviation.json'), JSON.stringify(policy))
  const exec = {name:'bash', arguments:{command:'example'}, callId:'1',signal:new AbortController().signal}
  set({deny_commands:['example'],mode:'block'})
  assert.equal((await pre(exec,next)).kind,'deny')
  set({watch_commands:['example'],required_text:{'reviews.jsonl':['review.text']}})
  assert.equal((await pre(exec,next)).kind,'allow')
  writeFileSync(join(tmp,'reviews.jsonl'),'{"review":{}}\n')
  const reply = await post(exec,{content:[{type:'text',text:'ok'}]},next)
  assert.match(JSON.stringify(reply.additionalContexts),/review.text missing/)
  assert.match(JSON.stringify(reply.additionalContexts),/10 watch/)
  console.log('DSH bridge passed: deny, repeated warning, first-write omission')
} finally {
  for (const dir of [tmp,tmp+'-logs']) rmSync(dir,{recursive:true,force:true})
}
