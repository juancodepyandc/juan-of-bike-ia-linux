"""Actual HTTP streaming against a temporary Ollama protocol fixture, no inference."""
import asyncio
import json
import tempfile
from pathlib import Path
import unittest
from unittest.mock import AsyncMock, patch
from aiohttp import web
import aiohttp
from agi_core.llm_gateway import LLMGateway, ModelReadTimeout, ModelContextOverflow, ModelIncompleteAnswer
from agi_core.mission_agent import AutonomousMissionAgent


class ModelTransportTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        context = patch('agi_core.mission_agent._cli_load_context_for_workspace',return_value={
            'skills_context':'Fixture catalog ' * 1000,'saved_agents':[]})
        context.start()
        self.addCleanup(context.stop)
        self.received,self.lines = [],[]
        self.http_errors = []
        self.delay_before_headers, self.delay_after_lines = 0, 0
        async def chat(request):
            self.received.append(await request.json())
            if self.http_errors:
                return web.json_response({"error":self.http_errors.pop(0)},status=400)
            await asyncio.sleep(self.delay_before_headers)
            response = web.StreamResponse(headers={'Content-Type':'application/x-ndjson'})
            await response.prepare(request)
            for line in self.lines:
                await response.write((json.dumps(line)+'\n').encode())
            await asyncio.sleep(self.delay_after_lines)
            await response.write_eof()
            return response
        app = web.Application()
        app.router.add_post('/api/chat',chat)
        async def running_models(request):
            return web.json_response({'models':[
                {'name':'other:local','context_length':8192}, {'name':'fixture:local','context_length':4096}]})
        app.router.add_get('/api/ps',running_models)
        self.runner = web.AppRunner(app)
        await self.runner.setup()
        site = web.TCPSite(self.runner,'127.0.0.1',0)
        await site.start()
        port = site._server.sockets[0].getsockname()[1]
        self.gateway = LLMGateway(f'http://127.0.0.1:{port}')

    async def asyncTearDown(self):
        await self.runner.cleanup()

    async def test_native_options_and_measured_usage_cross_real_http(self):
        self.lines = [{'message':{'content':'Observed answer'}},
                      {'done':True,'eval_count':10,'eval_duration':500000000,'prompt_eval_count':23}]
        metrics = []
        with patch.dict('os.environ',{'AURORA_MODEL_OPTIONS':'{}'}):
            chunks = [c async for c in self.gateway.chat_chunks([{'role':'user','content':'Test'}], 'fixture:local',on_metrics=metrics.append)]
        self.assertEqual(''.join(chunks),'Observed answer')
        self.assertEqual(self.received[0]['options'],{})
        self.assertNotIn('format',self.received[0])
        self.assertNotIn('think',self.received[0])
        self.assertEqual(metrics[0]['tokens_per_second'],20)
        self.assertEqual(metrics[0]['prompt_eval_count'],23)

    async def test_structured_response_rejects_trailing_value_before_waiting_for_eos(self):
        self.lines=[{'message':{'content':'{"tool":"finish"}'}},
                    {'message':{'content':' \n {"tool":"another"}'}}]
        self.delay_after_lines=.8
        with patch.object(self.gateway,'timeout',return_value=aiohttp.ClientTimeout(total=None,sock_read=.3)):
            with self.assertRaisesRegex(ModelIncompleteAnswer,'trailing data'):
                _=[c async for c in self.gateway.chat_chunks([],'fixture:local',response_format={'type':'object'})]

    async def test_structured_boundary_handles_escaped_strings_arrays_and_fragmented_json(self):
        values=[{'text':'Braces } { and a quote " and slash \\','items':[{'value':1},[2,3]]},
                [{'text':'] [ escaped " and \\'},True,None]]
        for expected in values:
            with self.subTest(root=type(expected).__name__):
                raw=json.dumps(expected)
                self.lines=[{'message':{'content':char}} for char in ' \n'+raw+'\n '] + [{'done':True}]
                schema={'type':'object' if isinstance(expected,dict) else 'array'}
                answer=''.join([c async for c in self.gateway.chat_chunks([],'fixture:local',response_format=schema)])
                self.assertEqual(json.loads(answer),expected)

    async def test_structured_truncated_container_is_not_a_complete_answer(self):
        self.lines=[{'message':{'content':'{"items":[1,2'}},{'done':True,'done_reason':'length'}]
        with self.assertRaisesRegex(ModelIncompleteAnswer,'incomplete JSON container'):
            _=[c async for c in self.gateway.chat_chunks([],'fixture:local',response_format={'type':'object'})]

    async def test_unformatted_text_and_formatted_scalars_keep_their_existing_contract(self):
        for response_format,answer in ((None,'{} then {}'),({'type':'string'},'"scalar text"')):
            with self.subTest(response_format=response_format):
                self.lines=[{'message':{'content':answer}},{'done':True}]
                actual=''.join([c async for c in self.gateway.chat_chunks([],'fixture:local',response_format=response_format)])
                self.assertEqual(actual,answer)

    async def test_model_timeout_before_first_block_names_server_and_model(self):
        self.delay_before_headers = .8
        with patch.object(self.gateway, 'timeout', return_value=aiohttp.ClientTimeout(total=None, sock_read=.3)):
            with self.assertRaisesRegex(ModelReadTimeout, 'Ollama:.*fixture:local.*avant le premier bloc'):
                _ = [c async for c in self.gateway.chat_chunks([], 'fixture:local')]

    async def test_per_mission_context_crosses_http_for_actions_and_review(self):
        self.lines = [{'message':{'content':'Observed'}},{'done':True}]
        gateway = LLMGateway(self.gateway.ollama_url,context_tokens=8192)
        with patch.dict('os.environ',{'AURORA_MODEL_OPTIONS':'{"temperature":0.2,"num_ctx":4096}'}):
            _ = [c async for c in gateway.chat_chunks([],'fixture:local')]
            await gateway.generate('Review','Evidence','fixture:local')
            _ = [c async for c in self.gateway.chat_chunks([],'fixture:local')]
        self.assertEqual([p['options']['num_ctx'] for p in self.received],[8192,8192,4096])
        self.assertTrue(all(p['options']['temperature']==0.2 for p in self.received))

    async def test_model_timeout_mid_answer_is_not_a_successful_completion(self):
        self.lines = [{'message': {'content': 'partial'}}]
        self.delay_after_lines = .8
        metrics = []
        # Leave room for Windows socket scheduling before the first block;
        # the deliberate stall still exceeds the read deadline substantially.
        with patch.object(self.gateway, 'timeout', return_value=aiohttp.ClientTimeout(total=None, sock_read=.3)):
            with self.assertRaisesRegex(ModelReadTimeout, 'apres 7 caracteres'):
                _ = [c async for c in self.gateway.chat_chunks([], 'fixture:local', on_metrics=metrics.append)]
        self.assertEqual(metrics, [])

    async def test_zero_read_timeout_cannot_disable_deadline_by_accident(self):
        with patch.dict('os.environ', {'AURORA_MODEL_READ_TIMEOUT': '0'}):
            with self.assertRaisesRegex(ValueError, 'AURORA_MODEL_READ_TIMEOUT'):
                self.gateway.timeout()

    async def test_mission_action_uses_structured_output_over_real_transport(self):
        self.lines = [{'message':{'content':'{"tool":"finish","args":{"message":"Done"}}'}}, {'done':True}]
        with tempfile.TemporaryDirectory() as workspace:
            agent = AutonomousMissionAgent('test','Answer the request',workspace,'fixture:local')
            agent.gateway = self.gateway
            response = ''.join([c async for c in agent._chat_chunks([{'role':'user','content':'Test'}])])
        self.assertEqual(json.loads(response)['tool'],'finish')
        schema = self.received[0]['format']
        for branch in schema['oneOf']:
            self.assertEqual(set(branch['required']),{'tool','args'})
            self.assertEqual(branch['properties']['args']['type'],'object')
            self.assertFalse(branch['additionalProperties'])
            self.assertFalse(branch['properties']['args']['additionalProperties'])

    async def test_decoding_schema_uses_current_criteria_and_filters_disallowed_worker_tools(self):
        self.lines = [{'message':{'content':'{"tool":"finish","args":{"message":"Done"}}'}},{'done':True}]
        with tempfile.TemporaryDirectory() as workspace:
            agent = AutonomousMissionAgent('test','Inspect',workspace,'fixture:local','SAFE',depth=1)
            agent.gateway = self.gateway
            agent.state['criteria'] = ['Exact content']
            _ = [c async for c in agent._chat_chunks([{'role':'user','content':'Test'}])]
        schema = self.received[0]['format']
        selected = [b['properties']['tool']['const'] for b in schema['oneOf']]
        self.assertNotIn('spawn_agent',selected)
        self.assertNotIn('write_file',selected)
        verify = next(b for b in schema['oneOf'] if b['properties']['tool']['const']=='verify')
        checks = verify['properties']['args']['properties']['checks']['items']['anyOf']
        self.assertTrue(all('criterion' in c['required'] for c in checks))
        self.assertTrue(all(c['properties']['criterion']['enum']==['Exact content'] for c in checks))
        self.assertNotIn('command',[c['properties']['kind']['const'] for c in checks])

    async def test_decoding_verification_targets_unverified_criteria_first(self):
        self.lines = [{'message':{'content':'{"tool":"finish","args":{"message":"Done"}}'}},{'done':True}]
        with tempfile.TemporaryDirectory() as workspace:
            agent = AutonomousMissionAgent('test','Inspect',workspace,'fixture:local')
            agent.gateway = self.gateway
            agent.state.update(criteria=['Already checked','Still missing'],verified=['Already checked'])
            _ = [c async for c in agent._chat_chunks([{'role':'user','content':'Test'}])]
        verify = next(b for b in self.received[0]['format']['oneOf'] if b['properties']['tool']['const']=='verify')
        checks = verify['properties']['args']['properties']['checks']['items']['anyOf']
        self.assertTrue(all(c['properties']['criterion']['enum']==['Still missing'] for c in checks))

    async def test_completion_review_keeps_verdict_schema_through_generate(self):
        verdict = {'approved':True,'unmet':[],'reason':'Observed evidence','issues':[]}
        self.lines = [{'message':{'content':json.dumps(verdict)}}, {'done':True}]
        with tempfile.TemporaryDirectory() as workspace:
            agent = AutonomousMissionAgent('test','Answer the request',workspace,'fixture:local')
            agent.gateway = self.gateway
            self.assertEqual(await agent._review_completion('Done'),verdict)
        schema = self.received[0]['format']
        approve,reject = schema['oneOf']
        for branch in (approve,reject):
            self.assertEqual(set(branch['required']),{'approved','unmet','reason','issues'})
        self.assertIs(approve['properties']['approved']['const'],True)
        self.assertEqual(approve['properties']['unmet'],{'const':[]})
        self.assertEqual(approve['properties']['issues'],{'const':[]})
        self.assertIs(reject['properties']['approved']['const'],False)
        self.assertEqual(reject['properties']['unmet']['minItems'],1)
        self.assertEqual(reject['properties']['issues']['minItems'],1)

    async def test_verified_actions_decode_only_a_completion_proposal(self):
        self.lines=[{'message':{'content':'{"tool":"finish","args":{"message":"Ready for review"}}'}},{'done':True}]
        with tempfile.TemporaryDirectory() as workspace:
            agent=AutonomousMissionAgent('phase','Delegate and verify',workspace,'fixture:local')
            agent.gateway=self.gateway
            agent.state.update(criteria=['Actual result'],verified=['Actual result'],required_tools=['spawn_agent'],
                               executed_tools=['spawn_agent'],last_change=2,last_verify=3)
            _=[c async for c in agent._chat_chunks([{'role':'user','content':'Verified state'}])]
        tools=[b['properties']['tool']['const'] for b in self.received[0]['format']['oneOf']]
        self.assertEqual(tools,['finish'])
        self.assertIs(self.received[0]['think'],False)

    async def test_work_decoding_remains_available_for_missing_or_rejected_proofs(self):
        self.lines=[{'message':{'content':'{"tool":"inspect_runtime","args":{}}'}},{'done':True}]
        variants=[{'criteria':[],'verified':[]}, {'verified':[]}, {'last_change':4},
                  {'executed_tools':[]}, {'completion_review_gap':True}, {'pending':{'tool':'run_command'}}]
        with tempfile.TemporaryDirectory() as workspace:
            for change in variants:
                with self.subTest(change=change):
                    agent=AutonomousMissionAgent('phase','Delegate and verify',workspace,'fixture:local')
                    agent.gateway=self.gateway
                    agent.state.update(plan=['Delegate and verify the saved result'],
                                       criteria=['Actual result'],verified=['Actual result'],required_tools=['spawn_agent'],
                                       executed_tools=['spawn_agent'],last_change=2,last_verify=3)
                    agent.state.update(change)
                    _=[c async for c in agent._chat_chunks([{'role':'user','content':'Needs work'}])]
                    tools=[b['properties']['tool']['const'] for b in self.received[-1]['format']['oneOf']]
                    self.assertIn('write_file',tools)
                    self.assertIn('verify',tools)
                    self.assertNotIn('think',self.received[-1])

    async def test_reasoning_only_exhaustion_reports_cause_without_exposing_trace(self):
        self.lines=[{'message':{'thinking':'fixture internal reasoning'}},
                    {'done':True,'done_reason':'length','eval_count':12}]
        metrics=[]
        with self.assertRaisesRegex(RuntimeError,'complete answer.*done_reason=.*length.*answer_chars=0') as failure:
            _=[c async for c in self.gateway.chat_chunks([],'fixture:local',on_metrics=metrics.append)]
        self.assertEqual(metrics[0]['thinking_chars'],len('fixture internal reasoning'))
        self.assertEqual(metrics[0]['done_reason'],'length')
        self.assertNotIn('fixture internal reasoning',str(failure.exception))

    async def test_context_window_uses_the_selected_loaded_runner(self):
        self.assertEqual(await self.gateway.running_context_window('fixture:local'),4096)
        self.assertIsNone(await self.gateway.running_context_window('missing:local'))

    async def test_invented_review_requirement_is_rechecked_and_not_treated_as_user_instruction(self):
        with tempfile.TemporaryDirectory() as workspace:
            agent = AutonomousMissionAgent('test','If interrupted, write a recovery note',workspace,'fixture:local')
            reject = {'approved':False,'unmet':['Wait for the original script'],'reason':'Invented requirement',
                      'issues':[{'request_quote':'Wait for the original script','gap':'Not waited','evidence_ids':[]}]}
            approve = {'approved':True,'unmet':[],'reason':'Recovery permitted by the actual request','issues':[]}
            agent.gateway.generate = AsyncMock(side_effect=[json.dumps(reject),json.dumps(approve)])
            with patch.object(agent,'_emit',AsyncMock()) as emit:
                self.assertEqual(await agent._review_completion('Recovery note written'),approve)
            self.assertEqual(agent.gateway.generate.await_count,2)
            calls = agent.gateway.generate.call_args_list
            self.assertIn('quote an actual request requirement',calls[1].args[0])
            self.assertEqual(emit.call_args.args[0],'review_recheck')

    async def test_grounded_wrong_content_remains_rejected_after_recheck(self):
        with tempfile.TemporaryDirectory() as workspace:
            agent = AutonomousMissionAgent('test','Write the value 25',workspace,'fixture:local')
            agent.state['evidence'] = [{'id':'actual','tool':'read_file','ok':True,'result':{'content':'15'}}]
            reject = {'approved':False,'unmet':['Wrong value'],'reason':'Current content is 15',
                      'issues':[{'request_quote':'the value 25','gap':'Observed 15','evidence_ids':['actual']}]}
            agent.gateway.generate = AsyncMock(return_value=json.dumps(reject))
            self.assertEqual(await agent._review_completion('Done'),reject)
            self.assertEqual(agent.gateway.generate.await_count,2)

    async def test_hallucinated_evidence_id_or_conflicting_approval_never_passes(self):
        with tempfile.TemporaryDirectory() as workspace:
            agent = AutonomousMissionAgent('test','Write the value 25',workspace,'fixture:local')
            issue = {'request_quote':'the value 25','gap':'No verified value','evidence_ids':['invented']}
            for verdict in ({'approved':False,'unmet':['Gap'],'reason':'Bad source','issues':[issue]},
                            {'approved':True,'unmet':['Gap'],'reason':'Conflict','issues':[issue]},
                            {'approved':False,'unmet':['Gap'],'reason':'Ungrounded','issues':[]}):
                with self.subTest(verdict=verdict):
                    agent.gateway.generate = AsyncMock(return_value=json.dumps(verdict))
                    with self.assertRaises(ValueError):
                        await agent._review_completion('Done')

    async def test_large_review_evidence_is_bounded_and_marked_over_real_transport(self):
        verdict = {'approved':False,'unmet':['Missing proof'],'reason':'Truncated observation',
                   'issues':[{'request_quote':'Preserve this original objective','gap':'Missing proof','evidence_ids':[]}]}
        self.lines = [{'message':{'content':json.dumps(verdict)}},{'done':True}]
        with tempfile.TemporaryDirectory() as workspace:
            agent = AutonomousMissionAgent('test','Preserve this original objective',workspace,'fixture:local')
            agent.gateway = self.gateway
            agent.state.update(context_window=4096,context_chars_per_token=1,max_reply_tokens=300,
                               evidence=[{'id':'actual','tool':'run_command','ok':True,'result':{'output':'x'*60000}}])
            result = await agent._review_completion('Proposed result')
        self.assertFalse(result['approved'])
        messages = self.received[0]['messages']
        self.assertLessEqual(sum(len(m['content']) for m in messages),agent._context_chars())
        value = json.loads(messages[1]['content'])
        self.assertEqual(value['original_request'],'Preserve this original objective')
        self.assertTrue(value['observations'][0]['result_truncated'])

    async def test_review_reads_current_deliverable_instead_of_assuming_old_write_metadata(self):
        verdict = {'approved':False,'unmet':['Wrong saved field'],'reason':'Observed actual JSON',
                   'issues':[{'request_quote':'consommation','gap':'Saved consumption instead','evidence_ids':[]}]}
        self.lines = [{'message':{'content':json.dumps(verdict)}},{'done':True}]
        with tempfile.TemporaryDirectory() as workspace:
            path = Path(workspace)/'answer.json'
            path.write_text('{"consumption":136}')
            agent = AutonomousMissionAgent('test','Save a JSON field named consommation',workspace,'fixture:local')
            agent.gateway = self.gateway
            agent.state['evidence'] = [{'id':'old','tool':'write_file','ok':True,'result':{'path':str(path),'bytes':20,'sha256':'old'}}]
            result = await agent._review_completion('Saved the requested output')
            value = json.loads(self.received[0]['messages'][1]['content'])
            actual = next(e for e in value['observations'] if e['tool']=='read_file')
            self.assertEqual(actual['result']['content'],path.read_text(encoding="utf-8"))
            self.assertNotEqual(actual['result']['sha256'],'old')
            self.assertFalse(result['approved'])

    async def test_truncated_model_stream_cannot_be_a_complete_answer(self):
        self.lines = [{'message':{'content':'Partial response'}}]
        with self.assertRaisesRegex(RuntimeError,'complete answer'):
            async for _ in self.gateway.chat_chunks([{'role':'user','content':'Test'}],'fixture:local'):
                pass

    async def test_model_error_is_not_reinterpreted_as_an_answer(self):
        self.lines = [{'error':'Model unavailable'}]
        with self.assertRaisesRegex(RuntimeError,'Model unavailable'):
            async for _ in self.gateway.chat_chunks([{'role':'user','content':'Test'}],'fixture:local'):
                pass


    async def test_context_rejection_preserves_only_measured_counts(self):
        self.http_errors = ['request (14233 tokens) exceeds the available context size (4096 tokens), try increasing it']
        with self.assertRaisesRegex(RuntimeError, '14233.*4096') as failure:
            _ = [c async for c in self.gateway.chat_chunks([], 'fixture:local')]
        self.assertEqual(failure.exception.request_tokens,14233)
        self.assertEqual(failure.exception.context_tokens,4096)
        self.assertNotIn('http://',str(failure.exception))

    async def test_unknown_bad_request_does_not_leak_body_or_endpoint(self):
        self.http_errors = ['untrusted error with secret=fixture-private-value']
        with self.assertRaisesRegex(RuntimeError, 'Ollama.*HTTP 400') as failure:
            _ = [c async for c in self.gateway.chat_chunks([], 'fixture:local')]
        self.assertNotIn('fixture-private-value',str(failure.exception))
        self.assertNotIn('http://',str(failure.exception))
        self.assertEqual(len(self.received),1)

    async def test_context_rejection_compacts_once_without_replaying_tools(self):
        self.http_errors = ['request (14233 tokens) exceeds the available context size (4096 tokens), try increasing it']
        self.lines = [{'message':{'content':'{"tool":"inspect_runtime","args":{}}'}},{'done':True}]
        with tempfile.TemporaryDirectory() as workspace:
            agent = AutonomousMissionAgent('overflow','Preserve the exact original objective',workspace,'fixture:local')
            agent.gateway = self.gateway
            agent.state['messages'] = [{'role':'system','content':agent._system_prompt()},{'role':'user','content':agent.request_text}]
            # A persisted pre-migration prompt contained entire unrelated catalogs.
            agent.state['messages'][0]['content'] += 'Legacy advisory catalog. ' * 1000
            original = agent._messages()
            with patch.object(agent,'_emit',AsyncMock()) as emit:
                reply = ''.join([c async for c in agent._chat_chunks(original)])
            self.assertEqual(json.loads(reply)['tool'],'inspect_runtime')
            self.assertEqual(len(self.received),2)
            repaired = self.received[1]['messages']
            self.assertIn(agent.request_text,[m['content'] for m in repaired])
            self.assertLess(sum(len(m['content']) for m in repaired),sum(len(m['content']) for m in original))
            self.assertEqual(self.received[0]['format'],self.received[1]['format'])
            self.assertEqual(agent.state['action_count'],0)
            self.assertTrue(any(c.args[0]=='context_recovery' for c in emit.call_args_list))

    async def test_context_retry_is_bounded_even_if_runner_rejects_again(self):
        self.http_errors = ['request (14233 tokens) exceeds the available context size (4096 tokens)']*3
        with tempfile.TemporaryDirectory() as workspace:
            agent = AutonomousMissionAgent('overflow','Keep the goal',workspace,'fixture:local')
            agent.gateway = self.gateway
            agent.state['messages'] = [{'role':'system','content':agent._system_prompt()},{'role':'user','content':agent.request_text}]
            # A persisted pre-migration prompt contained entire unrelated catalogs.
            agent.state['messages'][0]['content'] += 'Legacy advisory catalog. ' * 1000
            with self.assertRaisesRegex(RuntimeError,'14233.*4096'):
                _ = [c async for c in agent._chat_chunks(agent._messages())]
        self.assertEqual(len(self.received),2)


    async def test_partial_answer_is_never_retried_as_context_repair(self):
        async def partial(*args,**kwargs):
            yield 'partial answer'
            raise ModelContextOverflow(14233,4096)
        with tempfile.TemporaryDirectory() as workspace:
            agent = AutonomousMissionAgent('partial','Keep the goal',workspace,'fixture:local')
            with patch.object(agent.gateway,'chat_chunks',partial), patch.object(agent,'_execution_messages',AsyncMock()) as repair:
                observed=[]
                with self.assertRaises(ModelContextOverflow):
                    async for chunk in agent._chat_chunks([{'role':'user','content':agent.request_text}]):
                        observed.append(chunk)
                self.assertEqual(observed,['partial answer'])
                repair.assert_not_awaited()

    async def test_immutable_goal_too_large_stops_before_retry_and_keeps_all_text(self):
        self.http_errors = ['request (14233 tokens) exceeds the available context size (4096 tokens)']
        with tempfile.TemporaryDirectory() as workspace:
            goal = 'Exact required detail ' * 1000
            agent = AutonomousMissionAgent('large',goal,workspace,'fixture:local')
            agent.gateway = self.gateway
            agent.state['messages']=[{'role':'system','content':agent._system_prompt()},{'role':'user','content':goal}]
            from dataclasses import replace
            agent.policy=replace(agent.policy,auto_context_max_tokens=4096)
            with self.assertRaisesRegex(RuntimeError,'immutable goal'):
                _=[c async for c in agent._chat_chunks(agent._messages())]
            self.assertEqual(agent.state['goal'],goal)
            self.assertEqual(agent.state['messages'][1]['content'],goal)
            self.assertEqual(len(self.received),1)
