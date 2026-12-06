import json

from tests.support import ClassroomTest, scenario


class AnswerReviewFlowTests(ClassroomTest):
    def open_and_load(self, attempt_id='t1'):
        opened = self.t('/answer-review/open', attempt_id=attempt_id, desk_id=self.desk)
        self.assertEqual(opened['status'], 'opened')
        ticket = opened['ticket']
        loaded = self.p('/answer-review/load', ticket=ticket)
        self.assertEqual(loaded, {'status': 'loaded', 'attempt_id': attempt_id})
        return ticket

    def test_two_desk_review_fixes_paper(self):
        self.start()
        ticket = self.open_and_load()
        self.assertEqual(set(ticket), {'attempt_id', 'learner_id', 'edition_id', 'desk_id', 'answers'})
        self.assertEqual(ticket['answers'], ['甲', '乙', '丙', '丁'])
        self.assertEqual(ticket['desk_id'], self.desk)
        serialized = json.dumps(ticket, ensure_ascii=False)
        self.assertNotIn('correct', serialized)
        self.assertNotIn('hint', serialized)

        # 两台装妥后，对端停机仍可凭本端当前修订存草答。
        self.stop_practice()
        teacher_first = self.t('/answer-review/draft', attempt_id='t1', request_id='t-d1',
                               base_rev=0, answer_id='甲')
        self.assertEqual(teacher_first, {'status': 'saved', 'attempt_id': 't1',
                                         'request_id': 't-d1', 'rev': 1, 'answer_id': '甲'})
        # 练习台恢复后再停教师台，练习台独立存稿。
        self.restart_practice_only()
        self.stop_teacher()
        practice_first = self.p('/answer-review/draft', attempt_id='t1', request_id='p-d1',
                                base_rev=0, answer_id='乙')
        self.assertEqual(practice_first['rev'], 1)
        self.open_teacher()

        reading = self.t('/answer-review/read', attempt_id='t1')
        self.assertEqual(reading, {'status': 'ready',
                                   'teacher': {'rev': 1, 'answer_id': '甲'},
                                   'practice': {'rev': 1, 'answer_id': '乙'}})

        # 练习台乙→丙→乙，即使改回同一答案，修订仍递增到 3。
        self.assertEqual(self.p('/answer-review/draft', attempt_id='t1', request_id='p-d2',
                                base_rev=1, answer_id='丙')['rev'], 2)
        self.assertEqual(self.p('/answer-review/draft', attempt_id='t1', request_id='p-d3',
                                base_rev=2, answer_id='乙')['rev'], 3)

        # 任一端先存新版，旧修订的确认返回 409，不成卷。
        stale = self.t('/answer-review/confirm', expect=409, attempt_id='t1',
                       request_id='submit-old', teacher_rev=1, practice_rev=1,
                       selected_side='teacher')
        self.assertEqual(stale['status'], 'conflict')
        self.assertIsNone(self.t('/history', attempt_id='t1')['answer'])
        self.t('/answer', expect=409, attempt_id='t1', answer_id='甲')
        self.t('/seal', expect=409, attempt_id='t1', request_id='finish')

        # 重新汇读后用新确认号、练习台第 3 修订选 practice，正式答案为乙，判错。
        latest = self.t('/answer-review/read', attempt_id='t1')
        self.assertEqual(latest['practice'], {'rev': 3, 'answer_id': '乙'})
        confirmed = self.t('/answer-review/confirm', attempt_id='t1', request_id='submit-new',
                           teacher_rev=1, practice_rev=3, selected_side='practice')
        receipt = {
            'attempt_id': 't1', 'request_id': 'submit-new',
            'teacher_rev': 1, 'practice_rev': 3, 'selected_side': 'practice',
            'answer': {'attempt_id': 't1', 'edition_id': 'touch-v1',
                       'answer_id': '乙', 'correct': False},
        }
        self.assertEqual(confirmed, {'status': 'confirmed', 'receipt': receipt})

        # 确认先成立，两端新存稿都 409；旧存稿原号仍可复领。
        self.t('/answer-review/draft', expect=409, attempt_id='t1', request_id='t-late',
               base_rev=1, answer_id='丁')
        self.p('/answer-review/draft', expect=409, attempt_id='t1', request_id='p-late',
               base_rev=3, answer_id='甲')
        self.assertEqual(self.t('/answer-review/draft', attempt_id='t1', request_id='t-d1',
                                base_rev=0, answer_id='甲'), teacher_first)
        self.assertEqual(self.p('/answer-review/draft', attempt_id='t1', request_id='p-d3',
                                base_rev=2, answer_id='乙')['rev'], 3)

        history_answer = self.t('/history', attempt_id='t1')['answer']
        self.assertEqual(history_answer, receipt['answer'])

        # 重开后原确认号同参复领同一份首执。
        self.restart()
        replayed = self.t('/answer-review/confirm', attempt_id='t1', request_id='submit-new',
                          teacher_rev=1, practice_rev=3, selected_side='practice')
        self.assertEqual(replayed, confirmed)

        sealed = self.t('/seal', attempt_id='t1', request_id='finish')
        self.assertEqual(sealed['status'], 'sealed')
        self.assertEqual(sealed['summary']['answer'], receipt['answer'])
        self.assertEqual(sealed['summary']['answer_review'], receipt)
        self.assertEqual(self.t('/lookup', attempt_id='t1', request_id='finish'), sealed)

        # 定卷后原 /answer 同参复领固定答案，异参 409。
        self.assertEqual(self.t('/answer', attempt_id='t1', answer_id='乙'), receipt['answer'])
        self.t('/answer', expect=409, attempt_id='t1', answer_id='甲')

        actual = {'selected': receipt['selected_side'], 'answer': receipt['answer']['answer_id'],
                  'correct': receipt['answer']['correct'], 'stale': stale['status']}
        expected = {'selected': 'practice', 'answer': '乙', 'correct': False, 'stale': 'conflict'}
        scenario('r1', {'teacher_drafts': ['甲'], 'practice_drafts': ['乙', '丙', '乙']},
                 expected, actual,
                 {'seal_answer_review': receipt, 'history': receipt['answer']},
                 {'seal_answer_review': sealed['summary']['answer_review'],
                  'history': history_answer},
                 ['review/teacher.py', 'review/practice.py', 'review/drafts.py',
                  'closeout/seal.py', 'learners/answers.py'],
                 '按 touch-v1 正确答案甲核对，选练习台乙即判错；改回同号仍递增修订，旧核对 409。')

    def restart_practice_only(self):
        self.stop_practice()
        from tests.support import RunningServer
        from practice.http import serve_practice
        self.practice = RunningServer(serve_practice(self.practice_path, self.desk, 0))
        self.relay.target = self.practice.port

    def test_open_and_load_are_idempotent(self):
        self.start()
        opened = self.t('/answer-review/open', attempt_id='t1', desk_id=self.desk)
        ticket = opened['ticket']
        self.assertEqual(self.t('/answer-review/open', attempt_id='t1', desk_id=self.desk), opened)
        self.assertEqual(self.p('/answer-review/load', ticket=ticket),
                         {'status': 'loaded', 'attempt_id': 't1'})
        self.assertEqual(self.p('/answer-review/load', ticket=ticket)['status'], 'loaded')
        # 装载件只交指定练习台。
        self.p('/answer-review/load', expect=409, ticket={**ticket, 'desk_id': 'other-desk'})
        self.t('/answer-review/open', expect=409, attempt_id='t1', desk_id='other-desk')

    def test_review_opens_once_and_guards_original_paths(self):
        self.start()
        # 未开题不能开办。
        self.t('/answer-review/open', expect=404, attempt_id='missing', desk_id=self.desk)
        self.open_and_load()
        # 校对题次不得用原 /answer 抢先交卷，也不能再签离线单。
        self.t('/answer', expect=409, attempt_id='t1', answer_id='甲')
        self.t('/issue', expect=409, attempt_id='t1', offer_id='o1', desk_id=self.desk,
               options=['abc', 'acd'])
        # 未定卷不得收课。
        self.t('/seal', expect=409, attempt_id='t1', request_id='finish')
        # 普通题次沿用旧行为。
        self.start('plain')
        plain = self.t('/answer', attempt_id='plain', answer_id='甲')
        self.assertTrue(plain['correct'])
        sealed = self.t('/seal', attempt_id='plain', request_id='done')
        self.assertEqual(sealed['status'], 'sealed')
        self.assertNotIn('answer_review', sealed['summary'])

    def test_draft_rules_and_error_codes(self):
        self.start()
        self.open_and_load()
        # 未知引用 404。
        self.t('/answer-review/draft', expect=404, attempt_id='ghost', request_id='x',
               base_rev=0, answer_id='甲')
        self.p('/answer-review/draft', expect=404, attempt_id='ghost', request_id='x',
               base_rev=0, answer_id='甲')
        # 格式错误 422：修订号非法、答案不在原题版。
        self.t('/answer-review/draft', expect=422, attempt_id='t1', request_id='bad-rev',
               base_rev=-1, answer_id='甲')
        self.t('/answer-review/draft', expect=422, attempt_id='t1', request_id='bad-ans',
               base_rev=0, answer_id='题外')
        self.p('/answer-review/draft', expect=422, attempt_id='t1', request_id='bad-ans',
               base_rev=0, answer_id='题外')
        # 未装载的练习台草答 404。
        self.start('other')
        self.t('/answer-review/open', attempt_id='other', desk_id=self.desk)
        self.p('/answer-review/draft', expect=404, attempt_id='other', request_id='p1',
               base_rev=0, answer_id='甲')

        first = self.t('/answer-review/draft', attempt_id='t1', request_id='d1',
                       base_rev=0, answer_id='甲')
        # 旧 base_rev 失效 409；同号异参 409。
        self.t('/answer-review/draft', expect=409, attempt_id='t1', request_id='d2',
               base_rev=0, answer_id='乙')
        self.t('/answer-review/draft', expect=409, attempt_id='t1', request_id='d1',
               base_rev=0, answer_id='乙')
        # 同号同参复领原修订，即使已有新版。
        self.assertEqual(self.t('/answer-review/draft', attempt_id='t1', request_id='d2x',
                                base_rev=1, answer_id='丙')['rev'], 2)
        self.assertEqual(self.t('/answer-review/draft', attempt_id='t1', request_id='d1',
                                base_rev=0, answer_id='甲'), first)

    def test_confirm_validation_and_read_pending(self):
        self.start()
        self.open_and_load()
        self.t('/answer-review/draft', attempt_id='t1', request_id='td',
               base_rev=0, answer_id='甲')
        self.p('/answer-review/draft', attempt_id='t1', request_id='pd',
               base_rev=0, answer_id='乙')
        # 修订号必须为正整数，selected_side 只能取两端。
        self.t('/answer-review/confirm', expect=422, attempt_id='t1', request_id='c0',
               teacher_rev=0, practice_rev=1, selected_side='teacher')
        self.t('/answer-review/confirm', expect=422, attempt_id='t1', request_id='c0',
               teacher_rev=1, practice_rev=1, selected_side='learner')
        # 对端停机：汇读与确认结局未明，返回 202；查询不推进。
        self.stop_practice()
        pending_read = self.t('/answer-review/read', expect=202, attempt_id='t1')
        self.assertEqual(pending_read['status'], 'pending')
        pending_confirm = self.t('/answer-review/confirm', expect=202, attempt_id='t1',
                                 request_id='c-pending', teacher_rev=1, practice_rev=1,
                                 selected_side='teacher')
        self.assertEqual(pending_confirm['status'], 'pending')
        self.assertIsNone(self.t('/history', attempt_id='t1')['answer'])
        # 待核期间本端仍可存稿。
        self.assertEqual(self.t('/answer-review/draft', attempt_id='t1', request_id='td2',
                                base_rev=1, answer_id='丁')['rev'], 2)
        self.restart_practice_only()
        # 练习台恢复后同号同参续办：教师修订已前进，原参数应 409，换号核对成功。
        self.t('/answer-review/confirm', expect=409, attempt_id='t1', request_id='c-pending',
               teacher_rev=1, practice_rev=1, selected_side='teacher')
        confirmed = self.t('/answer-review/confirm', attempt_id='t1', request_id='c-final',
                           teacher_rev=2, practice_rev=1, selected_side='teacher')
        self.assertEqual(confirmed['receipt']['answer']['answer_id'], '丁')
        self.assertFalse(confirmed['receipt']['answer']['correct'])

    def test_pending_confirm_number_binds_its_parameters(self):
        self.start()
        self.open_and_load()
        self.t('/answer-review/draft', attempt_id='t1', request_id='td',
               base_rev=0, answer_id='甲')
        self.p('/answer-review/draft', attempt_id='t1', request_id='pd',
               base_rev=0, answer_id='乙')
        self.stop_practice()
        args = dict(attempt_id='t1', request_id='hold', teacher_rev=1, practice_rev=1,
                    selected_side='teacher')
        first = self.t('/answer-review/confirm', expect=202, **args)
        self.assertEqual(first['status'], 'pending')
        # 同号同参可续办，仍是 202；同号改参直接 409，不等待对端。
        again = self.t('/answer-review/confirm', expect=202, **args)
        self.assertEqual(again['status'], 'pending')
        changed = self.t('/answer-review/confirm', expect=409, **{**args, 'selected_side': 'practice'})
        self.assertEqual(changed['status'], 'conflict')
        # 查询（汇读）不推进待核状态。
        self.assertEqual(self.t('/answer-review/read', expect=202, attempt_id='t1')['status'],
                         'pending')
        self.restart_practice_only()
        done = self.t('/answer-review/confirm', **args)
        self.assertEqual(done['status'], 'confirmed')
        self.assertEqual(done['receipt']['answer']['answer_id'], '甲')

    def test_pending_offline_offer_must_settle_before_seal(self):
        self.start()
        # 校对开办前先留一张待核离线单和待核在线提示。
        ticket, _ = self.issue_and_load(['ab', 'acd'])
        waiting = self.t('/hint', attempt_id='t1', request_id='online', hint_id='ab')
        self.assertEqual(waiting['status'], 'pending')
        self.open_and_load()
        self.t('/answer-review/draft', attempt_id='t1', request_id='td',
               base_rev=0, answer_id='甲')
        self.p('/answer-review/draft', attempt_id='t1', request_id='pd',
               base_rev=0, answer_id='甲')
        receipt = self.t('/answer-review/confirm', attempt_id='t1', request_id='c1',
                         teacher_rev=1, practice_rev=1, selected_side='teacher')['receipt']
        # 旧提示未核齐：收课先待核。
        sealed = self.t('/seal', attempt_id='t1', request_id='finish')
        self.assertEqual(sealed, {'status': 'pending', 'offers': ['o1']})
        returned = self.t('/return', attempt_id='t1', offer_id='o1', request_id='ret')
        self.assertEqual(returned['outcome']['kind'], 'returned')
        sealed = self.t('/seal', attempt_id='t1', request_id='finish')
        self.assertEqual(sealed['status'], 'sealed')
        self.assertEqual(sealed['summary']['answer_review'], receipt)
        self.assertEqual(sealed['summary']['hints'], [])
        self.assertEqual(self.t('/lookup', attempt_id='t1', request_id='finish'), sealed)
        self.assertEqual(ticket['attempt_id'], 't1')

    def test_confirmation_reply_lost_is_replayed_after_restart(self):
        self.start()
        self.open_and_load()
        self.t('/answer-review/draft', attempt_id='t1', request_id='td',
               base_rev=0, answer_id='甲')
        self.p('/answer-review/draft', attempt_id='t1', request_id='pd',
               base_rev=0, answer_id='甲')
        dropped = self.relay.drop_next('/answer-review/finalize')
        # 教师台没收到应答：练习台侧已封存，教师台只记下待核确认号，返回 202。
        lost = self.t('/answer-review/confirm', expect=202, attempt_id='t1', request_id='c1',
                      teacher_rev=1, practice_rev=1, selected_side='teacher')
        self.assertEqual(lost['status'], 'pending')
        self.assertIsNotNone(dropped.remote)
        # 两台重开（练习台库保留封存标记），同号同参复领同一份首执。
        self.restart()
        confirmed = self.t('/answer-review/confirm', attempt_id='t1', request_id='c1',
                           teacher_rev=1, practice_rev=1, selected_side='teacher')
        self.assertEqual(confirmed['status'], 'confirmed')
        replayed = self.t('/answer-review/confirm', attempt_id='t1', request_id='c1',
                          teacher_rev=1, practice_rev=1, selected_side='teacher')
        self.assertEqual(replayed, confirmed)
        # 另号确认一律 409，原收课首执与确认应答相同。
        self.t('/answer-review/confirm', expect=409, attempt_id='t1', request_id='c2',
               teacher_rev=1, practice_rev=1, selected_side='teacher')
        sealed = self.t('/seal', attempt_id='t1', request_id='finish')
        self.assertEqual(sealed['summary']['answer_review'], confirmed['receipt'])

    def test_ticket_identity_is_fixed_and_guarded(self):
        self.start()
        opened = self.t('/answer-review/open', attempt_id='t1', desk_id=self.desk)
        ticket = opened['ticket']
        # 篡改装载件身份或题版答案都会被练习台拒绝。
        self.p('/answer-review/load', expect=422, ticket={**ticket, 'answers': []})
        self.p('/answer-review/load', expect=422, ticket={**ticket, 'attempt_id': '  '})
        self.p('/answer-review/load', expect=422, ticket={'attempt_id': 't1'})
        # 原件重投复领，既有装载的身份不随重投改变。
        self.assertEqual(self.p('/answer-review/load', ticket=ticket)['status'], 'loaded')
        self.p('/answer-review/load', expect=409,
               ticket={**ticket, 'learner_id': 'learner-2'})
        # 串题：练习台只认装载件绑定的题次。
        self.start('t2')
        self.p('/answer-review/draft', expect=404, attempt_id='t2', request_id='x',
               base_rev=0, answer_id='甲')
        self.t('/answer-review/open', attempt_id='t2', desk_id=self.desk)
        # 串台：教师台只向注册练习台开办。
        self.t('/answer-review/open', expect=409, attempt_id='t2', desk_id='desk-b')


if __name__ == '__main__':
    import unittest
    unittest.main()
