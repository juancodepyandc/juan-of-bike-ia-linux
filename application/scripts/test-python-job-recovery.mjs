import fs from 'node:fs'
import vm from 'node:vm'
import assert from 'node:assert/strict'
import ts from 'typescript'
const source=fs.readFileSync(new URL('../src/hooks/useTauri.ts',import.meta.url),'utf8')
const parsed=ts.createSourceFile('useTauri.ts',source,ts.ScriptTarget.Latest,true)
const fn=parsed.statements.find(n=>ts.isFunctionDeclaration(n)&&n.name?.text==='peekResumableJob')
const code=ts.transpileModule(fn.getText(parsed).replace(/^export /,''),{compilerOptions:{target:ts.ScriptTarget.ES2022}}).outputText
let handle='retained-job',response=new Response('{"status":"running"}',{headers:{'Content-Type':'application/json'}})
const sandbox={getBridgeUrl:()=>'',isTauriRuntime:()=>true,recallJobId:()=>handle,forgetJobId:()=>{handle=null},fetch:async()=>response}
vm.runInNewContext(code,sandbox)
assert.equal((await sandbox.peekResumableJob('model_ia')).status,'running','native async jobs must also reconnect')
response=new Response('{"error":"unauthorized"}',{status:401,headers:{'Content-Type':'application/json'}})
assert.equal(await sandbox.peekResumableJob('model_ia'),null);assert.equal(handle,'retained-job')
response=new Response('<html>proxy</html>',{headers:{'Content-Type':'text/html'}})
assert.equal(await sandbox.peekResumableJob('model_ia'),null);assert.equal(handle,'retained-job')
response=new Response('{}',{status:404})
assert.equal(await sandbox.peekResumableJob('model_ia'),null);assert.equal(handle,null)
console.log('Native/browser job recovery: a missing job clears its handle; authentication or HTML proxy failures preserve it')

const viewSource = fs.readFileSync(new URL('../src/views/ModelView.tsx', import.meta.url), 'utf8')
const view = ts.createSourceFile('ModelView.tsx', viewSource, ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX)
function findNode(node, predicate) {
  return predicate(node) ? node : ts.forEachChild(node, child => findNode(child, predicate))
}
const recovery = findNode(view, node => ts.isVariableDeclaration(node) && node.name.getText(view) === 'recovererResultat')
const finishedTick = findNode(view, node => ts.isIfStatement(node) && node.expression.getText(view) === "info && info.status === 'done'")
assert.doesNotMatch(finishedTick.thenStatement.getText(view), /completeThreeDMission\s*\(/)
const transpile = input => ts.transpileModule(input, { compilerOptions: { target: ts.ScriptTarget.ES2022 } }).outputText
const parserSource = fs.readFileSync(new URL('../src/utils/pythonResult.ts', import.meta.url), 'utf8')
const recoverSource = recovery.initializer.arguments[0].getText(view)
  .replace("await import('../utils/runtime')", 'runtime')
  .replace("await import('../hooks/useTauri.ts')", 'tauri')
const mesh = '/output/3d/juan_bike_123/modele/scene_monde.glb'

async function recover(job, exists = true, httpStatus = 200) {
  const calls = new Map()
  const record = name => (...args) => calls.set(name, [...(calls.get(name) || []), args])
  const context = {
    runtime: { getBridgeUrl: () => '' },
    tauri: { fsReadText: async () => '{}' },
    fetch: async () => new Response(JSON.stringify(job), { status: httpStatus }),
    fsExists: async path => exists && path === mesh,
    readPersistedThreeDMission: () => ({ rawPrompt: 'Scène' }),
    lastMeshPathRef: { current: null },
    toAssetUrl: path => path,
    ...Object.fromEntries([
      'setError', 'setProgress', 'completeThreeDMission', 'startOrUpdateThreeDMission',
      'setModelUrl', 'setViewerWebUrl', 'setWalkUrl', 'setViewerFullscreen',
      'pushMessage', 'clearResumableJob', 'setPendingJobBanner',
    ].map(name => [name, record(name)])),
  }
  const run = vm.runInNewContext(transpile(parserSource.replaceAll('export function', 'function')
    + '\nconst recovererResultat = ' + recoverSource + '\nrecovererResultat'), context)
  await run('scene-job')
  return calls
}

const resultJob = (result, exitCode) => ({
  status: 'done', exitCode, output: `PROGRESS:juge:mesure\n${JSON.stringify(result, null, 2)}`,
})
const rejected = await recover(resultJob({ ok: false, error: 'panne du juge', final_mesh: mesh }, 1))
assert.equal(rejected.has('completeThreeDMission'), false)
assert.equal(rejected.get('startOrUpdateThreeDMission')[0][0].status, 'error')
assert.equal(rejected.get('startOrUpdateThreeDMission')[0][0].resultUrl, null)
assert.equal(rejected.get('setModelUrl')[0][0], mesh)
assert.equal(rejected.get('setViewerFullscreen')[0][0], false)
assert.match(rejected.get('setError')[0][0], /Aperçu.*panne du juge/)
assert.equal(rejected.has('pushMessage'), false)
assert.deepEqual(rejected.get('clearResumableJob'), [['model'], ['model_ia']])

const accepted = await recover(resultJob({ ok: true, final_mesh: mesh }, 0))
assert.equal(accepted.get('completeThreeDMission')[0][0].meshUrl, mesh)
assert.equal(accepted.get('pushMessage')[0][1].images[0], mesh)
assert.equal(accepted.has('startOrUpdateThreeDMission'), false)

for (const [job, exists] of [
  [resultJob({ ok: true, final_mesh: mesh }, 1), true],
  [resultJob({ ok: false, final_mesh: mesh }, 0), true],
  [resultJob({ final_mesh: mesh }, 0), true],
  [resultJob({ ok: true, final_mesh: mesh }, 0), false],
  [{ status: 'done', exitCode: 1, output: '', error: 'processus interrompu' }, false],
]) {
  const failed = await recover(job, exists)
  assert.equal(failed.has('completeThreeDMission'), false)
  assert.equal(failed.get('startOrUpdateThreeDMission')[0][0].status, 'error')
}
const unavailable = await recover({ error: 'unauthorized' }, true, 401)
assert.equal(unavailable.has('clearResumableJob'), false)
assert.equal(unavailable.has('completeThreeDMission'), false)
console.log('Viewer recovery: only a positive terminal result with an existing mesh completes the mission')


const failureDetail = vm.runInNewContext(transpile(
  parserSource.replaceAll('export function', 'function') + '\npythonFailureDetail'
))
assert.equal(failureDetail(
  'PROGRESS:reference:identité établie\n' + JSON.stringify({ ok: false, error: "moteur d’images indisponible" }),
  '[identite_visuelle] ancres établies',
), "moteur d’images indisponible")
assert.equal(failureDetail('', 'Traceback: erreur non structurée'), 'Traceback: erreur non structurée')
console.log('Python error reporting: the engine outcome takes precedence over progress logs')
