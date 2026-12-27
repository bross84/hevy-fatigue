"""The logger's former name is gone from the project's files, its screens and what the coach is told (#366).

The only places that may still use it are listed below. Remove the stage 4 entries when stage 4 lands.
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
from training import storage as logger
from training import app as training

ROOT = Path(__file__).resolve().parent.parent
RETIRED = 'rack' + 'book'  # in two pieces, so this file does not match its own search
DAY = date(2026, 11, 5)

# Whole paths that may use it. Nothing else is skipped as a whole.
ARCHIVE = 'docs/archive/'  # permanent: dated notes keep their original wording
STAGE_4_FILES = {'tools/verify_production_copy.py', 'docker-compose.cutover-review.yml'}  # stage 4 deletes both

# Exact words that may still appear, and where (None: anywhere).
ALLOWED = {
    # Permanent: saved trial records are written and read back with these exact words.
    'existing_' + RETIRED: {'training/fatigue_trial.py', 'training/fatigue_trial_replay.py'},
    RETIRED + '-pre-movement': {'training/fatigue_trial.py'},
    # Permanent: exports saved before the rename still open.
    RETIRED + '-trial-dashboard.json': {'tools/replay_recommendations.py'},
    # Until stage 4: the two settings and the history file's name.
    RETIRED.upper() + '_DB_PATH': None,
    RETIRED.upper() + '_READ_ONLY_PREVIEW': None,
    RETIRED + '.db': None,
}

# Not part of the project: what .gitignore leaves out, and notes kept only on one computer.
SKIPPED_FOLDERS = {'.git', '.claude', '.venv', '__pycache__', 'artifacts', 'pictures-inbox', 'data/analysis'}
SKIPPED_FILES = {'.git', '.env', 'HANDOFF.md', 'PLAN.md', 'dev-copy.ps1'}
SKIPPED_ENDINGS = ('.db', '.log', '.pyc')


def project_files():
    """(path from the root, file) for every file in the project, found without git: the image has none."""
    for folder, folders, names in os.walk(ROOT):
        base = Path(folder).relative_to(ROOT)
        folders[:] = sorted(name for name in folders
                            if name not in SKIPPED_FOLDERS and (base / name).as_posix() not in SKIPPED_FOLDERS)
        for name in sorted(names):
            path = (base / name).as_posix()
            if path not in SKIPPED_FILES and not name.endswith(SKIPPED_ENDINGS):
                yield path, Path(folder) / name


def leftovers(text, path=None):
    """Short excerpts around each use of the former name that is not an allowed word for this path."""
    for word, places in ALLOWED.items():
        if places is None or path in places:
            text = re.sub(r'(?<![\w-])' + re.escape(word) + r'(?![\w-])', ' ', text)
    return [text[max(0, m.start() - 40):m.end() + 40] for m in re.finditer(RETIRED, text, re.I)]


class ProjectFilesTests(TestCase):
    def test_no_project_file_uses_the_former_name(self):
        checked = 0
        for path, file in project_files():
            if path.startswith(ARCHIVE) or path in STAGE_4_FILES:
                continue
            with self.subTest(path=path):
                self.assertNotIn(RETIRED, path.lower())
                try:
                    text = file.read_text(encoding='utf-8')
                except UnicodeDecodeError:
                    continue  # pictures
                checked += 1
                self.assertEqual([], leftovers(text, path))
        self.assertGreater(checked, 300)

    def test_every_exception_is_still_needed(self):
        texts = {}
        for path, file in project_files():
            if path.endswith(('.py', '.yml')) or path == 'Dockerfile':
                texts[path] = file.read_text(encoding='utf-8')
        for word, places in ALLOWED.items():
            for place in places or [None]:
                with self.subTest(word=word, place=place):
                    found = [path for path, text in texts.items()
                             if word in text and path not in STAGE_4_FILES and place in (None, path)]
                    self.assertTrue(found, 'remove this exception')
        for path in STAGE_4_FILES:
            self.assertIn(path, texts, 'remove this exception')

    def test_only_the_exact_words_are_allowed(self):
        name = RETIRED.title()
        for allowed in (f'os.environ["{RETIRED.upper()}_DB_PATH"]', f'/training-data/{RETIRED}.db',
                        f'{RETIRED.upper()}_READ_ONLY_PREVIEW=1'):
            self.assertEqual([], leftovers(allowed), allowed)
        for refused in (f'from {RETIRED} import app', f'patch("{RETIRED}.database.get_db")', f'{RETIRED}/log.html',
                        f'{RETIRED.upper()}_DB_PATHS', f'old-{RETIRED}.db', f'{name}Charts.create()', f'<!-- {name} -->',
                        f'snapshot["existing_{RETIRED}"]', f'{RETIRED}-pre-movement', f'{RETIRED}-trial-dashboard.json'):
            self.assertEqual(1, len(leftovers(refused)), refused)
        self.assertEqual([], leftovers(f'snapshot["existing_{RETIRED}"]', 'training/fatigue_trial.py'))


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
                self.assertEqual([], leftovers(self.get(url)))

    def test_scripts_do_not_show_the_former_name(self):
        for folder, prefix in ((ROOT / 'static', '/static/'), (Path(training.PACKAGE_DIR) / 'static', '/training/static/')):
            paths = sorted(folder.rglob('*.js'))
            self.assertTrue(paths)
            for path in paths:
                url = prefix + path.relative_to(folder).as_posix()
                with self.subTest(url=url):
                    self.assertEqual([], leftovers(self.get(url)))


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
