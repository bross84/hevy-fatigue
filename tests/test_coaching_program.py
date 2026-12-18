"""The program setup reaches the coach as facts (#316). No provider calls; facts are built in memory."""
from unittest import TestCase
from unittest.mock import patch

import coaching
from rackbook import program_setup


def facts(**changes):
    base = dict(style='conjugate', style_name='Conjugate', day_count=4, rows=['ME', 'DE', 'RE'], loop_length=6,
                microcycles=[
                    dict(role='latest', cycle=1, micro=6, plan_name='KBR1.6', state='in progress', grid=6, lineup=[
                        dict(lift='Squat', work=[dict(row='ME', days=[1]), dict(row='DE', days=[3])]),
                        dict(lift='Bench', work=[dict(row='DE', days=[3]), dict(row='RE', days=[1, 4])])]),
                    dict(role='next', cycle=1, micro=7, plan_name=None, state='not saved yet', grid=1, lineup=[])],
                loop_finished=False, anchor_pending=False)
    base.update(changes)
    return base


def view():
    return dict(evidence={'generated_at': 'x'}, turns=[])


class ProgramBlockTests(TestCase):
    def test_nothing_saved_adds_nothing(self):
        self.assertEqual('', coaching.program_block(None))

    def test_the_grid_reads_as_facts_by_lift_and_day(self):
        text = coaching.program_block(facts())
        self.assertIn('PROGRAM SETUP', text)
        self.assertIn('never from a row name', text)
        self.assertIn('Style: Conjugate. Each lift rotates', text)
        self.assertIn('Days in a microcycle: 4, numbered 1 to 4 in order', text)
        self.assertIn('The loop has 6 microcycles', text)
        self.assertIn('Latest saved microcycle: cycle 1, microcycle 6 (KBR1.6), in progress; loop microcycle 6 of 6:', text)
        self.assertIn('  Squat: ME day 1; DE day 3', text)
        self.assertIn('  Bench: DE day 3; RE days 1 and 4', text)
        self.assertIn('Next microcycle: cycle 1, microcycle 7, not saved yet; loop microcycle 1 of 6:\n  no main lifts set', text)
        self.assertNotIn('week', text.lower())
        self.assertNotIn('run the same program again', text)

    def test_one_row_leaves_the_row_name_out(self):
        program = facts(style='linear', style_name='Linear', rows=['Lifts'], loop_length=1, microcycles=[
            dict(role='next', cycle=1, micro=1, plan_name=None, state='not saved yet', grid=1,
                 lineup=[dict(lift='Squat', work=[dict(row='Lifts', days=[1, 3])])])])
        text = coaching.program_block(program)
        self.assertIn('  Squat: days 1 and 3', text)
        self.assertIn('The loop has 1 microcycle;', text)

    def test_end_of_loop_asks_in_a_review_but_not_in_a_daily_check_in(self):
        program = facts(loop_finished=True)
        self.assertIn('run the same program again', coaching.program_block(program))
        self.assertIn('Program setup on the Microcycles page', coaching.program_block(program))
        self.assertNotIn('run the same program again', coaching.program_block(program, daily=True))

    def test_an_unconfirmed_new_cycle_is_called_an_assumption(self):
        self.assertIn('assumed from the microcycle number', coaching.program_block(facts(anchor_pending=True)))

    def test_the_block_sits_before_the_frozen_report(self):
        system = coaching._request(view(), 'hi', program=facts())[0]['content']
        self.assertLess(system.index('PROGRAM SETUP'), system.index('FROZEN TRAINING REPORT'))
        self.assertNotIn('PROGRAM SETUP', coaching._request(view(), 'hi')[0]['content'])

    def test_the_meter_counts_the_block(self):
        without = coaching.context_usage(view())['used']
        self.assertGreater(coaching.context_usage(view(), program=facts())['used'], without)

    def test_the_reserve_is_at_least_as_large_as_any_setup(self):
        reserve = len(coaching.program_block(program_setup.reserve_facts()))
        self.assertGreater(reserve, len(coaching.program_block(facts(loop_finished=True, anchor_pending=True))))
        self.assertLess(reserve, 20_000)


class RouteTests(TestCase):
    def test_the_conversation_meter_reads_the_saved_setup(self):
        import main
        with patch.object(main.program_setup, 'coach_facts', return_value=facts()) as read, \
                patch.object(main.coaching, 'live_planning', return_value=None):
            usage = main._with_context_usage(dict(view(), id='c'))['context_usage']
        read.assert_called_once_with()
        self.assertEqual(coaching.context_usage(view(), program=facts())['used'], usage['used'])
