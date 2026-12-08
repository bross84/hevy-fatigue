"""weekly-summary-v1 block parsing: pure, read-only, never a partial result. Temporary SQLite."""
import json
import os
import shutil
import tempfile
import unittest

os.environ.setdefault('RACKBOOK_DB_PATH', os.path.join(tempfile.mkdtemp(), 'import.db'))
from rackbook import weekly_summary
from rackbook.database import get_db, init_db


def summary(**changes):
    body = dict(version='weekly-summary-v1', verdict='keep', take='A steady week, nothing to change.',
                watch='', reasons=[dict(day=2, exercise_template_id='squat', tag='stress', why='Push stress ran high twice.')])
    body.update(changes)
    return body


def reply(body=None, before='Overall, a solid week.\n', after='\nSee you next week.'):
    return before + '```weekly-summary-v1\n' + json.dumps(summary() if body is None else body) + '\n```' + after


class WeeklySummaryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        os.environ['RACKBOOK_DB_PATH'] = os.path.join(self.tmp, 'test.db')
        init_db()
        with get_db() as conn:
            conn.executemany('INSERT INTO hevy_exercise_cache (id, title) VALUES (?, ?)',
                             [('squat', 'Squat (Barbell)'), ('bench', 'Bench Press (Barbell)')])

    def parse(self, text):
        with get_db() as conn:
            return weekly_summary.parse(conn, text)

    def test_valid_block_parses(self):
        result = self.parse(reply())
        self.assertEqual(result, dict(version='weekly-summary-v1', verdict='keep', take='A steady week, nothing to change.',
                                      watch='', reasons=[dict(day=2, exercise_template_id='squat', tag='stress',
                                                              why='Push stress ran high twice.')]))

    def test_missing_block_is_none(self):
        self.assertIsNone(self.parse('Just a plain reply with no block.'))

    def test_two_blocks_is_none(self):
        self.assertIsNone(self.parse(reply() + '\n' + reply()))

    def test_oversized_take_is_none(self):
        self.assertIsNone(self.parse(reply(summary(take='x' * 241))))

    def test_oversized_watch_is_none(self):
        self.assertIsNone(self.parse(reply(summary(watch='x' * 161))))

    def test_oversized_why_is_none(self):
        bad = summary(reasons=[dict(day=1, exercise_template_id='squat', tag='stress', why='x' * 121)])
        self.assertIsNone(self.parse(reply(bad)))

    def test_too_many_reasons_is_none(self):
        bad = summary(reasons=[dict(day=1, exercise_template_id='squat', tag='stress', why='why') for _ in range(31)])
        self.assertIsNone(self.parse(reply(bad)))

    def test_unknown_movement_id_dropped_block_still_valid(self):
        bad = summary(reasons=[dict(day=2, exercise_template_id='squat', tag='stress', why='Known movement.'),
                                dict(day=3, exercise_template_id='ghost', tag='trend', why='Unknown movement.')])
        result = self.parse(reply(bad))
        self.assertIsNotNone(result)
        self.assertEqual(len(result['reasons']), 1)
        self.assertEqual(result['reasons'][0]['exercise_template_id'], 'squat')

    def test_wrong_verdict_is_none(self):
        self.assertIsNone(self.parse(reply(summary(verdict='discard'))))

    def test_wrong_tag_is_none(self):
        bad = summary(reasons=[dict(day=1, exercise_template_id='squat', tag='mood', why='Not a real tag.')])
        self.assertIsNone(self.parse(reply(bad)))

    def test_unexpected_field_is_none(self):
        self.assertIsNone(self.parse(reply({**summary(), 'weights': {'squat': 100}})))

    def test_not_valid_json_is_none(self):
        self.assertIsNone(self.parse('```weekly-summary-v1\nnot json\n```'))

    def test_missing_reasons_defaults_to_empty_list(self):
        body = summary()
        del body['reasons']
        result = self.parse(reply(body))
        self.assertEqual(result['reasons'], [])

    def test_oversized_reply_is_none(self):
        self.assertIsNone(self.parse('x' * (weekly_summary.MAX_REPLY_CHARS + 1)))

    def test_block_over_max_chars_is_none(self):
        text = '```weekly-summary-v1\n' + 'x' * (weekly_summary.MAX_BLOCK_CHARS + 1) + '\n```'
        self.assertIsNone(self.parse(text))


if __name__ == '__main__':
    unittest.main()
