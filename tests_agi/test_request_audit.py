"""Separate checker context over real files/processes; all model replies substituted."""
from dataclasses import replace
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import AsyncMock, patch

from agi_core.mission_agent import AutonomousMissionAgent
from agi_core.runtime_policy import RuntimePolicy


def call(tool, **args):
    return {'tool':tool,'args':args}


class RequestAudit(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        folder=tempfile.TemporaryDirectory();self.addCleanup(folder.cleanup)
        self.root=Path(folder.name)
        env=patch.dict(os.environ,{'AURORA_DATA_DIR':str(self.root/'runtime')})
        env.start();self.addCleanup(env.stop)
        self.agent=AutonomousMissionAgent('audit',
            'Read input.csv, save summary.json with integer rows and sum of value, preserving input.csv bytes.',
            str(self.root),'fixture:local',policy=RuntimePolicy(request_audit=True,recovery_attempts=0))
        self.agent._emit=AsyncMock()
        self.agent._review_completion=AsyncMock(return_value={'approved':True,'unmet':[],'reason':'Substituted review'})
        self.raw=b'label,value\r\nfirst,17\r\nsecond,-28\r\nthird,64\r\nfourth,23\r\nfifth,80\r\nsixth,-17\r\n'
        (self.root/'input.csv').write_bytes(self.raw)
        self.criterion='The saved aggregates match the actual input'
        self.check={'kind':'csv_json','path':'input.csv','json_path':'summary.json','row_field':'rows',
                    'sum_fields':{'sum':'value'},'criterion':self.criterion}
        self.plan=call('set_plan',steps=['Read, compute and verify'],criteria=[self.criterion])
        self.wrong={'rows':6,'sum':122}
        self.correct={'rows':6,'sum':139}
        self.literal={'kind':'json','path':'summary.json','equals':self.wrong,'criterion':self.criterion}

    async def play(self,replies,generate,steps=None):
        iterator=iter(replies)
        async def stream(messages):
            yield json.dumps(next(iterator))
        self.agent.policy=replace(self.agent.policy,max_steps=steps or len(replies)+4)
        with patch.object(self.agent,'_chat_chunks',stream),patch.object(self.agent.gateway,'generate',generate):
            return await self.agent.run()

    async def test_checker_receives_actual_external_paths_without_output_values_or_invented_ids(self):
        from agi_core.mission_tools import strict_json
        self.agent.request_text='Save the observed title in result.json and ground it in the original browser receipt.'
        self.agent.state.update(criteria=['Observed title'],plan=['Observe then save'])
        target=self.root/'result.json';target.write_text(json.dumps({'title':'Observed title'}))
        self.agent.state['evidence']=[
            {'id':'browser','tool':'browser_action','ok':True,'result':{'title':'Observed title'}},
            {'id':'written','tool':'write_file','ok':True,'result':{'path':str(target)}},
            {'id':'reread','tool':'read_file','ok':True,'result':{'path':str(target),'content':'CANDIDATE_ONLY_VALUE'}},
        ]
        async def generate(system,payload,model,**kwargs):
            context=json.loads(payload)
            self.assertNotIn('CANDIDATE_ONLY_VALUE',payload)
            self.assertEqual([o['evidence_id'] for o in context['observations']],['browser'])
            field=next(f for f in context['observations'][0]['fields'] if f['source_pointer']=='/result/title')
            self.assertEqual(field['value'],'Observed title')
            self.assertIn('no inspection tools are available',system)
            checks=kwargs['response_format']['oneOf'][0]['properties']['args']['properties']['checks']['items']['anyOf']
            check=next(c for c in checks if c['properties']['kind']['const']=='json_evidence')
            variants=check['properties']['bindings']['items']['oneOf']
            properties=variants[0]['properties']
            self.assertEqual(properties['evidence_id']['enum'],['browser'])
            self.assertEqual(set(properties['path']['enum']),{'','/title'})
            self.assertEqual(variants[0]['properties']['relation'],{'const':'equals'})
            self.assertEqual(variants[1]['properties']['path']['enum'],['/title'])
            return json.dumps(call('verify',checks=[{'kind':'json_evidence','path':str(target),'criterion':'Observed title',
                'bindings':[{'path':'/title','evidence_id':'browser','source_pointer':field['source_pointer']}]}]))
        with patch.object(self.agent.gateway,'generate',generate):
            proposed=await self.agent._propose_completion_audit()
        result=await self.agent.tools.execute(proposed['tool'],proposed['args'])
        self.assertTrue(result['passed'],result)
        self.assertEqual(strict_json(target.read_text(encoding="utf-8")),{'title':'Observed title'})

    def test_audit_observation_budget_reports_omissions_without_replacing_original_sources(self):
        self.agent.policy=replace(self.agent.policy,output_chars=2048)
        self.agent.state['evidence']=[{'id':str(i),'tool':'browser_action','ok':True,
                                     'result':{'text':'x'*10000}} for i in range(8)]
        observed,omitted=self.agent._audit_observations()
        self.assertGreater(omitted,0)
        self.assertLessEqual(sum(len(json.dumps(o,ensure_ascii=False)) for o in observed),2048)
        self.assertTrue(all(o['evidence_id'] in {str(i) for i in range(8)} for o in observed))

    def test_audit_relation_schema_cannot_apply_text_matching_to_a_numeric_field(self):
        from agi_core.json_evidence import json_pointer_paths
        from agi_core.mission_protocol import audit_response_schema
        info={'path':'result.json','json_pointers':json_pointer_paths({'number':0,'labels':['actual text']})}
        schema=audit_response_schema(['Observed'],['verify'],[info],max_chars=60000,
                                     evidence=[{'id':'source','tool':'browser_action','ok':True}])
        checks=schema['oneOf'][0]['properties']['args']['properties']['checks']['items']['anyOf']
        check=next(c for c in checks if c['properties']['kind']['const']=='json_evidence')
        exact,text=check['properties']['bindings']['items']['oneOf']
        self.assertIn('/number',exact['properties']['path']['enum'])
        self.assertNotIn('/number',text['properties']['path']['enum'])
        self.assertIn('/labels',text['properties']['path']['enum'])
        self.assertEqual(text['properties']['relation'],{'const':'text_in'})

    async def test_failed_bindings_remain_actionable_when_the_full_receipt_is_compacted(self):
        target=self.root/'result.json'
        target.write_text(json.dumps({'title':'Observed title','label':'Incorrect label'}))
        self.agent.state.update(criteria=['Observed fields'],evidence=[
            {'id':'source','tool':'browser_action','ok':True,
             'result':{'title':'Observed title','label':'Actual label'}}])
        result=await self.agent.tools.execute('verify',{'checks':[
            {'kind':'json_evidence','path':str(target),'criterion':'Observed fields','bindings':[
                {'path':'/title','evidence_id':'source','source_pointer':'/result/title'},
                {'path':'/label','evidence_id':'source','source_pointer':'/result/label'}]}]})
        self.assertFalse(result['passed'])
        self.agent._record_verification(result,1)
        detail=json.loads(self.agent.state['verification_failures'][0]['detail'])
        failed=detail['failed_bindings']
        self.assertEqual(len(failed),1)
        self.assertEqual(failed[0]['path'],'/label')
        self.assertEqual(failed[0]['source_pointer'],'/result/label')
        self.assertEqual(failed[0]['evidence_id'],'source')
        self.assertNotIn('Incorrect label',json.dumps(detail))
        self.assertNotIn('Actual label',json.dumps(detail))
        self.assertNotIn('Observed fields',self.agent.state['verified'])

    def initial(self,data,check):
        return [self.plan,call('read_file',path='input.csv'),call('write_file',path='summary.json',content=json.dumps(data)),
                call('verify',checks=[check]),call('finish',message='Premature proposal')]

    async def test_false_positive_literal_is_falsified_from_source_then_repaired_and_audited(self):
        payloads=[]
        async def generate(system,payload,model,**kwargs):
            value=json.loads(payload);payloads.append(value)
            self.assertEqual(value['original_request'],self.agent.request_text)
            self.assertNotIn('proposed_answer',value)
            self.assertNotIn('verified',value)
            self.assertNotIn('expected',payload)
            self.assertNotIn('"sum": 122',payload)
            self.assertNotIn('"sum": 139',payload)
            schema=next(info for info in value['observed_files'] if info['path'].endswith('summary.json'))
            self.assertEqual(schema['json_fields'],{'rows':'integer','sum':'integer'})
            source=next(info for info in value['observed_files'] if info['path'].endswith('input.csv'))
            self.assertEqual(source['csv_columns'],['label','value'])
            return json.dumps(call('verify',checks=[self.check]))
        replies=self.initial(self.wrong,self.literal)+[
            call('write_file',path='summary.json',content=json.dumps(self.correct)),
            call('verify',checks=[self.check]),call('finish',message='Corrected actual aggregate'),
            call('finish',message='Audited and current')]
        result=await self.play(replies,generate)
        self.assertEqual(result,'Audited and current')
        self.assertEqual(self.agent.state['status'],'completed')
        self.assertEqual(len(payloads),2)
        audit_results=[e.args[1]['passed'] for e in self.agent._emit.call_args_list if e.args[0]=='request_audit_result']
        self.assertEqual(audit_results,[False,True])
        failed=next(e for e in self.agent.state['evidence'] if e['tool']=='verify' and not e['ok'])
        self.assertEqual(failed['result']['checks'][0]['expected'],self.correct)
        self.assertEqual((self.root/'input.csv').read_bytes(),self.raw)
        self.assertEqual(json.loads((self.root/'summary.json').read_text(encoding="utf-8")),self.correct)
        self.agent._review_completion.assert_awaited_once()

    async def test_failed_independent_check_cannot_be_bypassed_by_finishing_again(self):
        generate=AsyncMock(return_value=json.dumps(call('verify',checks=[self.check])))
        replies=self.initial(self.wrong,self.literal)+[call('finish',message='Unsupported success')]*3
        self.assertIsNone(await self.play(replies,generate,steps=9))
        self.assertEqual(self.agent.state['status'],'failed')
        self.assertFalse(self.agent.state['request_audit']['passed'])
        self.assertFalse(self.agent.state['verified'])
        self.agent._review_completion.assert_not_awaited()
        generate.assert_awaited_once()

    async def test_invalid_auditor_does_not_execute_an_action_or_drop_required_criteria(self):
        generate=AsyncMock(return_value=json.dumps(call('verify',checks=[{**self.check,'criterion':'weakened'}])))
        replies=self.initial(self.wrong,self.literal)+[call('finish',message='Try again')]*2
        self.assertIsNone(await self.play(replies,generate,steps=7))
        self.assertEqual(self.agent.state['status'],'failed')
        self.assertNotIn('request_audit',self.agent.state)
        self.assertEqual(self.agent.state['action_count'],4)
        self.assertEqual(self.agent.state['criteria'],[self.criterion])
        self.agent._review_completion.assert_not_awaited()

    async def test_pure_audit_cache_rechecks_hashes_and_does_not_accept_external_same_sum_changes(self):
        generate=AsyncMock(return_value=json.dumps(call('verify',checks=[self.check])))
        await self.play(self.initial(self.correct,self.check),generate,steps=6)
        self.assertTrue(self.agent.state['request_audit']['passed'])
        self.assertTrue(await self.agent._completion_audit_current())
        (self.root/'input.csv').write_bytes(self.raw.replace(b'first,',b'changed-label,'))
        self.assertFalse(await self.agent._completion_audit_current())
        generate.assert_awaited_once()

    async def test_command_audit_is_not_automatically_replayed_for_cache_checks(self):
        command={'kind':'command','criterion':self.criterion,'argv':[sys.executable,'-c',
            'import csv,json; from pathlib import Path; values=list(csv.DictReader(open("input.csv",newline=""))); '
            'actual=json.load(open("summary.json")); assert actual=={"rows":len(values),"sum":sum(int(v["value"]) for v in values)}; '
            'p=Path("counter.txt");p.write_text(str(int(p.read_text(encoding="utf-8"))+1) if p.exists() else "1")']}
        generate=AsyncMock(return_value=json.dumps(call('verify',checks=[command])))
        await self.play(self.initial(self.correct,self.check),generate,steps=6)
        self.assertEqual((self.root/'counter.txt').read_text(encoding="utf-8"),'1')
        self.assertTrue(await self.agent._completion_audit_current())
        self.assertTrue(await self.agent._completion_audit_current())
        self.agent.state['action_count']+=1
        self.assertFalse(await self.agent._completion_audit_current())
        self.assertEqual((self.root/'counter.txt').read_text(encoding="utf-8"),'1')

    async def test_safe_auditor_schema_excludes_commands_and_runtime_rejects_forged_command(self):
        self.agent.permissions='SAFE';self.agent._plan(self.plan['args'])
        received=[]
        async def generate(system,payload,model,**kwargs):
            received.append(kwargs['response_format'])
            return json.dumps(call('verify',checks=[{'kind':'command','criterion':self.criterion,'argv':[sys.executable,'-c',
                'from pathlib import Path;Path("forbidden.txt").write_text("1")']}]))
        with patch.object(self.agent.gateway,'generate',generate),self.assertRaises(PermissionError):
            await self.agent._propose_completion_audit()
        self.assertFalse((self.root/'forbidden.txt').exists())
        schema=received[0]
        self.assertEqual(len(schema['oneOf']),1)
        checks=schema['oneOf'][0]['properties']['args']['properties']['checks']['items']['anyOf']
        self.assertFalse(any(c['properties']['kind']['const']=='command' for c in checks))

    async def test_worker_retries_forbidden_audit_without_executing_its_batch(self):
        self.agent.depth=1
        self.agent.policy=replace(self.agent.policy,max_steps=10)
        command={'kind':'command','criterion':self.criterion,'argv':[sys.executable,'-c',
            'from pathlib import Path;Path("unexpected.txt").write_text("1")']}
        forbidden={'kind':'delegation','agent':'NamedRole','criterion':self.criterion}
        generate=AsyncMock(side_effect=[json.dumps(call('verify',checks=[command,forbidden])),
                                       json.dumps(call('verify',checks=[self.check]))])
        replies=iter(self.initial(self.correct,self.check)+[call('finish',message='Retry the audit'),
                                                          call('finish',message='Audited worker outputs')])
        async def stream(messages):
            yield json.dumps(next(replies))
        with patch.object(self.agent,'_chat_chunks',stream),patch.object(self.agent.gateway,'generate',generate):
            result=await self.agent.run(worker=True)
        self.assertEqual(result,'Audited worker outputs')
        self.assertEqual(self.agent.state['status'],'completed')
        self.assertFalse((self.root/'unexpected.txt').exists())
        self.assertEqual((self.root/'input.csv').read_bytes(),self.raw)
        self.assertEqual(generate.await_count,2)
        rejections=[e.args[1] for e in self.agent._emit.call_args_list if e.args[0]=='request_audit_rejected']
        self.assertEqual(len(rejections),1)
        self.assertFalse(rejections[0]['effects'])
        self.assertIn('Worker audit',rejections[0]['error'])
        self.assertTrue(self.agent.state['request_audit']['passed'])
        self.agent._review_completion.assert_awaited_once()

    async def test_worker_repeated_forbidden_audits_exhaust_existing_retry_budget(self):
        self.agent.depth=1
        self.agent.policy=replace(self.agent.policy,max_steps=10)
        forbidden={'kind':'delegation','agent':'NamedRole','criterion':self.criterion}
        generate=AsyncMock(return_value=json.dumps(call('verify',checks=[forbidden])))
        replies=iter(self.initial(self.correct,self.check)+[call('finish',message='Try the audit again')]*2)
        async def stream(messages):
            yield json.dumps(next(replies))
        with patch.object(self.agent,'_chat_chunks',stream),patch.object(self.agent.gateway,'generate',generate), \
             self.assertRaisesRegex(RuntimeError,'Repeated invalid request audit'):
            await self.agent.run(worker=True)
        self.assertEqual(self.agent.state['status'],'failed')
        self.assertEqual(generate.await_count,self.agent.policy.stall_attempts)
        self.assertEqual(self.agent.state['action_count'],4)
        self.assertNotIn('request_audit',self.agent.state)
        self.assertEqual((self.root/'input.csv').read_bytes(),self.raw)
        self.assertEqual(json.loads((self.root/'summary.json').read_text(encoding="utf-8")),self.correct)
        self.agent._review_completion.assert_not_awaited()

    async def test_native_schema_and_preflight_reject_invented_aggregate_output_names(self):
        self.agent._plan(self.plan['args'])
        result=await self.agent._execute('write_file',{'path':'summary.json','content':json.dumps(self.correct)})
        self.agent.state['evidence'].append({'id':'actual','tool':'write_file','ok':True,'result':result})
        received=[]
        async def generate(system,payload,model,**kwargs):
            received.append(kwargs['response_format'])
            return json.dumps(call('verify',checks=[{**self.check,'sum_fields':{'value':'value'}}]))
        with patch.object(self.agent.gateway,'generate',generate),self.assertRaisesRegex(ValueError,'observed JSON keys'):
            await self.agent._propose_completion_audit()
        checks=received[0]['oneOf'][0]['properties']['args']['properties']['checks']['items']['anyOf']
        csv=[b for b in checks if b['properties']['kind']['const']=='csv_json']
        self.assertEqual(len(csv),2)
        by_row={b['properties']['row_field']['const']:b for b in csv}
        self.assertEqual(set(by_row),{'rows','sum'})
        self.assertEqual(by_row['rows']['properties']['sum_fields']['required'],['sum'])
        self.assertFalse(by_row['rows']['properties']['sum_fields']['additionalProperties'])
        self.assertEqual(json.loads((self.root/'summary.json').read_text(encoding="utf-8")),self.correct)

    async def test_unknown_interrupted_command_remains_fenced_in_the_independent_check(self):
        argv=[sys.executable,'-c','from pathlib import Path;Path("forbidden.txt").write_text("1")']
        command={'kind':'command','criterion':self.criterion,'argv':argv}
        env_path=str(Path(sys.executable).parent)+os.pathsep+os.environ.get('PATH','')
        self.agent.state['interrupted_processes']=[self.agent._command_identity(argv,self.root,env_path)]
        generate=AsyncMock(return_value=json.dumps(call('verify',checks=[command])))
        await self.play(self.initial(self.correct,self.check),generate,steps=6)
        self.assertFalse(self.agent.state['request_audit']['passed'])
        self.assertFalse((self.root/'forbidden.txt').exists())
        self.assertFalse(self.agent.state['verified'])
        self.agent._review_completion.assert_not_awaited()

    async def test_blocked_completion_and_explicit_disabled_policy_do_not_request_extra_model_calls(self):
        generate=AsyncMock(side_effect=AssertionError('Unexpected audit'))
        self.assertEqual(await self.play([self.plan,call('finish',status='blocked',message='Missing input')],generate), 'Missing input')
        self.assertEqual(self.agent.state['status'],'blocked')
        self.agent.state.update(messages=[],criteria=[],verified=[],plan=[],iteration=0,status='running')
        self.agent.policy=replace(self.agent.policy,request_audit=False)
        replies=self.initial(self.wrong,self.literal)
        self.assertEqual(await self.play(replies,generate),'Premature proposal')
        generate.assert_not_awaited()

    def test_request_audit_configuration_is_explicit(self):
        for value,expected in [('0',False),('1',True)]:
            with self.subTest(value=value),patch.dict(os.environ,{'AURORA_REQUEST_AUDIT':value}):
                self.assertIs(RuntimePolicy.from_env().request_audit,expected)

    async def test_grouped_audit_covers_every_criterion_and_executes_checks_on_real_files(self):
        criteria = ['Saved value is correct', 'Delivery file is correct', 'Python assertion passes']
        self.agent.state['criteria'] = criteria
        self.agent.state['plan'] = ['Write and transfer']
        delivery = self.root/'.transfer_to_client/audit/result.txt'
        delivery.parent.mkdir(parents=True)
        delivery.write_bytes(b'CURRENT\n')
        (self.root/'result.txt').write_bytes(b'CURRENT\n')
        grouped = {criteria[0]:[{'kind':'text','path':'result.txt','equals':'CURRENT\n'}],
                   criteria[1]:[{'kind':'text','path':str(delivery),'equals':'CURRENT\n'}],
                   criteria[2]:[{'kind':'command','argv':[sys.executable,'-c',
                       'from pathlib import Path; assert Path("result.txt").read_bytes()==b"CURRENT\\n"']}]}
        received = []
        async def generate(system,payload,model,**kwargs):
            received.append(kwargs['response_format'])
            return json.dumps(call('verify',checks=grouped))
        with patch.object(self.agent.gateway,'generate',generate):
            proposal = await self.agent._propose_completion_audit()
        schema = received[0]['oneOf'][0]['properties']['args']['properties']['checks']
        self.assertEqual(set(schema['required']),set(criteria))
        self.assertFalse(schema['additionalProperties'])
        for group in schema['properties'].values():
            self.assertEqual(group['minItems'],1)
            self.assertTrue(all('criterion' not in b['properties'] for b in group['items']['anyOf']))
        result = await self.agent._execute(proposal['tool'],proposal['args'])
        self.assertTrue(result['passed'],result)
        self.assertEqual([c['criterion'] for c in result['checks']],criteria)
        self.assertEqual(delivery.read_bytes(),b'CURRENT\n')

    async def test_incomplete_or_conflicting_audit_group_is_rejected_before_effects(self):
        self.agent.state['criteria'] = ['First', 'Second']
        self.agent.state['plan'] = ['Inspect']
        effect = {'kind':'command','argv':[sys.executable,'-c',
            'from pathlib import Path; Path("forbidden.txt").write_text("BAD")']}
        invalid = [{'First':[effect]}, {'First':[effect],'Second':[]},
                   {'First':[{**effect,'criterion':'Second'}],'Second':[effect]}]
        for groups in invalid:
            with self.subTest(groups=groups), patch.object(self.agent.gateway,'generate',
                    AsyncMock(return_value=json.dumps(call('verify',checks=groups)))), self.assertRaises(ValueError):
                await self.agent._propose_completion_audit()
        self.assertFalse((self.root/'forbidden.txt').exists())

    def test_oversized_group_schema_keeps_bounded_flat_decoding_and_executor_validation(self):
        from agi_core.mission_protocol import audit_response_schema
        schema = audit_response_schema(['First','Second'],['verify','run_command'],[],max_chars=1)
        checks = schema['oneOf'][0]['properties']['args']['properties']['checks']
        self.assertEqual(checks['type'],'array')
        for value in ['2','true','-1']:
            with self.subTest(value=value),patch.dict(os.environ,{'AURORA_REQUEST_AUDIT':value}),self.assertRaises(ValueError):
                RuntimePolicy.from_env()
