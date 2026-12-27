"""The app's former name no longer appears on screen or in what the coach is told (#366, stage 1).

Code comments, the chart helper's name and file or module paths still use it; they change in stage 2.
"""
from datetime import date, datetime, timedelta
import json
import os
from pathlib import Path
import re
import tempfile
from unittest import TestCase
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import coach_tools
import coaching
import coaching_agent
import coaching_compact
import main
import program_setup_draft
from database import Base, WorkoutLog, WorkoutSession
from rackbook import database as logger
from rackbook import main as training

ROOT = Path(__file__).resolve().parent.parent
RETIRED = 'rack' + 'book'  # in two pieces, so this file does not match its own search
DAY = date(2026, 11, 5)

# Strings are matched first and kept, so "https://…" inside one is never taken for a comment.
SCRIPT_TOKEN = re.compile(r'''("(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*'|`(?:\\.|[^`\\])*`)|/\*.*?\*/|//[^\n]*''', re.S)
SCRIPT_BLOCK = re.compile(r'(<(script|style)\b[^>]*>)(.*?)(</\2>)', re.S | re.I)
# Names stage 2 changes: the chart helper, and lowercase paths such as name/static/x.js or name.module.
STAGE_2_NAMES = re.compile(RETIRED.title() + r'Charts\b|\b' + RETIRED + r'(?:/[\w./-]+|\.[a-z_]\w*)')


def without_script_comments(text):
    return SCRIPT_TOKEN.sub(lambda match: match.group(1) or ' ', text)


def without_page_comments(text):
    text = re.sub(r'<!--.*?-->', ' ', text, flags=re.S)
    return SCRIPT_BLOCK.sub(lambda m: m.group(1) + without_script_comments(m.group(3)) + m.group(4), text)


def leftovers(text):
    """Short excerpts around each remaining use of the former name."""
    text = STAGE_2_NAMES.sub(' ', text)
    return [text[max(0, m.start() - 40):m.end() + 40] for m in re.finditer(RETIRED, text, re.I)]


def page_urls():
    """Every address that serves an HTML page, found by the file its handler returns."""
    host = ['/'] + ['/static/' + path.name for path in sorted((ROOT / 'static').glob('*.html'))]
    logging = []
    for route in training.app.routes:
        code = getattr(getattr(route, 'endpoint', None), '__code__', None)
        if code and any(isinstance(value, str) and value.endswith('.html') for value in code.co_consts):
            logging.append('/training' + route.path)
    return host, logging


class ServedPagesTests(TestCase):
    def setUp(self):
        self.client = TestClient(main.app)  # reads files only; no startup and no database

    def get(self, url):
        response = self.client.get(url)
        self.assertEqual(200, response.status_code, url)
        return response.text

    def test_every_logging_page_file_is_checked(self):
        served = {self.client.get(url).content for url in page_urls()[1]}
        for path in sorted(Path(training.PACKAGE_DIR).glob('*.html')):
            with self.subTest(page=path.name):
                self.assertTrue(path.read_bytes() in served, 'no page address serves this file')

    def test_pages_do_not_show_the_former_name(self):
        host, logging = page_urls()
        for url in host + logging:
            with self.subTest(url=url):
                self.assertEqual([], leftovers(without_page_comments(self.get(url))))

    def test_scripts_do_not_show_the_former_name(self):
        for folder, prefix in ((ROOT / 'static', '/static/'), (Path(training.PACKAGE_DIR) / 'static', '/training/static/')):
            paths = sorted(folder.rglob('*.js'))
            self.assertTrue(paths)
            for path in paths:
                url = prefix + path.relative_to(folder).as_posix()
                with self.subTest(url=url):
                    self.assertEqual([], leftovers(without_script_comments(self.get(url))))

    def test_the_search_ignores_comments_and_stage_2_names_but_not_messages(self):
        name = RETIRED.title()
        for hidden in (f'<!-- {name} --><p>Hi</p>', f'<script>// {name}\nrun()</script>', f'<script>/* {name}\n */</script>',
                       f'<script>{name}Charts.create()</script>', f'<style>/* {name} */</style>'):
            self.assertEqual([], leftovers(without_page_comments(hidden)), hidden)
        for shown in (f'<p>Saved in {name}</p>', f'<script>confirm("Only {name}\'s plan")</script>',
                      f"<script>say('see https://example.test/ or {name}')</script>", f'<script>say(`{name} rules`)</script>',
                      f'<p title="{RETIRED}">Hi</p>'):
            self.assertEqual(1, len(leftovers(without_page_comments(shown))), shown)


class CoachTests(TestCase):
    def test_instructions_do_not_use_the_former_name(self):
        texts = dict(brief=coaching.BRIEF, daily=coaching.DAILY_RECOMMENDATION_INSTRUCTIONS, chat=coaching.CHAT_STYLE,
                     lookups=coaching.LOOKUPS_NOTE, digest=coaching.DIGEST_NOTE, program=coaching.PROGRAM_INTRO,
                     styles=json.dumps(coaching.PROGRAM_STYLES), loop=coaching.PROGRAM_LOOP_FINISHED,
                     compact=coaching_compact.INSTRUCTIONS, setup=program_setup_draft.INSTRUCTIONS,
                     tools=json.dumps(coaching_agent.schemas(coach_tools.build_tools(None))))
        for key, text in texts.items():
            with self.subTest(text=key):
                self.assertTrue(text)
                self.assertNotIn(RETIRED, text.lower())

    def test_a_new_report_does_not_use_the_former_name(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, RACKBOOK_DB_PATH=str(Path(folder) / 'logging.db')):
            logger.init_db()
            engine = create_engine('sqlite://', connect_args={'check_same_thread': False}, poolclass=StaticPool)
            self.addCleanup(engine.dispose)
            Base.metadata.create_all(engine)
            with sessionmaker(bind=engine)() as db:
                for index in range(6):
                    day = DAY - timedelta(days=3 + 7 * index)
                    db.add(WorkoutSession(hevy_workout_id=str(index), workout_date=day, workout_title='Strength',
                                          start_time=datetime(day.year, day.month, day.day, 17)))
                    db.add(WorkoutLog(workout_id=str(index), date=day, exercise_id='sq', exercise_title='Squat',
                                      set_number=1, weight_lbs=220, reps=5, rpe=8))
                db.commit()
                text = json.dumps(coaching.build_report(db, today=DAY))
        for tag in ('training-stress-v2', 'training-progress-v1', 'training-microcycles-v1'):
            self.assertIn(tag, text)
        self.assertNotIn(RETIRED, text.lower())
