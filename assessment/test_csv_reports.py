import csv
import io
import json
from datetime import timedelta

from django.contrib.auth.models import User
from django.test import TestCase
from django.utils import timezone

from .models import (AssessmentResult, AssessmentRound, AssessmentSession,
                     ClinicianProfile, ResponseEvent)


class ResultsDashboardCsvTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='report-owner')
        self.profile = ClinicianProfile.objects.create(user=self.user, display_name='Report Owner')
        self.other_user = User.objects.create_user(username='other-owner')
        self.other_profile = ClinicianProfile.objects.create(user=self.other_user, display_name='Other Owner')
        self.now = timezone.now()
        self.session = self.make_session(self.profile, self.now, 'CURRENT')
        self.notes = 'Review shape errors, then repeat.\nPatient requested a break.'
        AssessmentResult.objects.create(
            session=self.session, completed_pairs=4, total_attempts=4, mistakes=1,
            accuracy_percent=75, avg_latency_ms=1800, fastest_latency_ms=1200,
            slowest_latency_ms=2400, completion_time_ms=45000, clinician_notes=self.notes,
        )
        for number, practice, mode, attempts in [
            (0, True, 'practice', [(False, 9000)]),
            (1, False, 'shape_direction', [(True, 1200), (False, 1800)]),
            (2, False, 'target_match', [(True, 2400), (True, 1800)]),
        ]:
            assessment_round = AssessmentRound.objects.create(
                session=self.session, round_number=number, is_practice=practice,
                mode=mode, pair_count=2, card_count=4,
            )
            for index, (correct, latency) in enumerate(attempts, 1):
                ResponseEvent.objects.create(
                    round=assessment_round, attempt_number=index, selected_cards=[0, 1],
                    target_shape='triangle', is_correct=correct, response_latency_ms=latency,
                )
        self.client.force_login(self.user)

    def make_session(self, profile, completed_at, code):
        return AssessmentSession.objects.create(
            clinician=profile, patient_code=code, participant_id='PARTICIPANT-1',
            birth_year=1995, age_bracket='30-44 years', language='Spanish', audio_voice='Male',
            difficulty='Advanced', status='COMPLETED', completed_at=completed_at,
            started_at=completed_at - timedelta(seconds=45),
            token_hash=AssessmentSession.hash_token(code), expires_at=self.now + timedelta(days=7),
        )

    def rows(self, response):
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.content.startswith(b'\xef\xbb\xbf'))
        return list(csv.reader(io.StringIO(response.content.decode('utf-8-sig'))))

    def table(self, rows, title):
        start = rows.index([title]) + 1
        headers = rows[start]
        records = []
        for row in rows[start + 1:]:
            if not row:
                break
            self.assertEqual(len(row), len(headers), title)
            records.append(dict(zip(headers, row)))
        return records

    def test_session_export_contains_dashboard_metrics_and_chart_sources(self):
        page = self.client.get(f'/results/{self.session.id}/')
        self.assertContains(page, '3 / 4 correct')
        rows = self.rows(self.client.get(f'/api/results/{self.session.id}/export.csv'))
        for field, value in [('Patient Code', 'CURRENT'), ('Birth Year', '1995'),
                             ('Age Bracket', '30-44 years'), ('Language', 'Spanish'),
                             ('Audio Guidance', 'Male'), ('Assessment Status', 'COMPLETED')]:
            self.assertIn([field, value], rows)
        for row in [['Levels Completed', '2', 'levels'], ['Correct Attempts', '3', 'attempts'],
                    ['Scored Pair Target', '4', 'pairs'], ['Overall Accuracy', '75.0', '%'],
                    ['Completion Time (display)', '0m 45s', '']]:
            self.assertIn(row, rows)
        review = self.table(rows, 'CLINICIAN REVIEW SUMMARY')
        self.assertEqual([row['Observation'] for row in review], page.context['review_summary'])
        self.assertIn('Overall accuracy was moderate at 75.0%.', [row['Observation'] for row in review])
        rounds = self.table(rows, 'ROUND-BY-ROUND PERFORMANCE')
        self.assertEqual([row['Description'] for row in rounds],
                         ['Practice: Shape Matching', 'Shape + Direction Matching', 'Target Match'])
        self.assertEqual(rounds[1]['Correct / Total'], '1 / 2')
        self.assertEqual(rounds[1]['Completion Time (display)'], '0m 08s')
        self.assertEqual(rounds[2]['Estimated Completion Time (seconds)'], '9.200')
        charts = self.table(rows, 'ACCURACY BY LEVEL')
        self.assertEqual([row['Accuracy (%)'] for row in charts], ['50.0', '100.0'])
        self.assertEqual([row['Average Response Time (seconds)'] for row in charts], ['1.50', '2.10'])
        trend = self.table(rows, 'RESPONSE TIME TREND')
        self.assertEqual([row['Scored Attempt Sequence'] for row in trend], ['1', '2', '3', '4'])
        self.assertEqual([float(row['Response Time (seconds)']) for row in trend], [1.2, 1.8, 2.4, 1.8])
        self.assertEqual(self.table(rows, 'ATTENTION CONSISTENCY')[0]['Response Time Variation (seconds)'], '0.4')
        self.assertEqual(self.table(rows, 'MEMORY PERFORMANCE TREND')[0]['Change Across Levels (percentage points)'], '+50.0')
        self.assertEqual(self.table(rows, 'COMMON ERROR PATTERNS')[0],
                         {'Error Pattern': 'Triangle (direction)', 'Mistakes': '1', 'Share of Errors (%)': '100'})
        attempts = self.table(rows, 'ATTEMPT-LEVEL DATA')
        self.assertEqual(len(attempts), 5)
        self.assertEqual(attempts[0]['Included in Clinical Score'], 'False')
        self.assertEqual(json.loads(attempts[0]['Selected Cards (JSON)']), [0, 1])
        self.assertEqual(self.table(rows, 'CLINICIAN NOTES')[0]['Notes'], self.notes)
        self.assertIn('No previous completed assessment',
                      self.table(rows, 'PREVIOUS ASSESSMENT COMPARISON')[0]['Comparison Status'])

    def test_history_and_bulk_details_preserve_clinician_ownership(self):
        previous = self.make_session(self.profile, self.now - timedelta(days=1), 'PREVIOUS')
        AssessmentResult.objects.create(session=previous, accuracy_percent=60, mistakes=2,
                                        total_attempts=5, avg_latency_ms=2000, completion_time_ms=50000)
        foreign = self.make_session(self.other_profile, self.now - timedelta(hours=1), 'FOREIGN-SECRET')
        AssessmentResult.objects.create(session=foreign, accuracy_percent=100, clinician_notes='Private notes')
        pending = self.make_session(self.profile, self.now, 'PENDING-RESULT')
        pending.status = 'PENDING'
        pending.save()
        AssessmentResult.objects.create(session=pending)
        no_result = self.make_session(self.profile, self.now, 'NO-RESULT')

        rows = self.rows(self.client.get(f'/api/results/{self.session.id}/export.csv'))
        comparison = {row['Metric']: row for row in self.table(rows, 'PREVIOUS ASSESSMENT COMPARISON')}
        self.assertEqual(comparison['Accuracy']['Change'], '15.0')
        self.assertEqual(float(comparison['Average Response Time']['Change']), -200)
        self.assertEqual(float(comparison['Completion Time']['Change']), -5000)
        self.assertEqual(comparison['Accuracy']['Previous Session ID'], str(previous.id))
        history = self.table(rows, 'RECENT ASSESSMENT HISTORY')
        self.assertEqual([row['History Session ID'] for row in history], [str(previous.id), str(self.session.id)])
        self.assertEqual(len(self.table(rows, 'PATIENT PROGRESS TREND')), 2)
        page = self.client.get(f'/results/{self.session.id}/')
        self.assertEqual(page.context['progress_comparison']['response_change_ms'], -200)

        response = self.client.get('/dashboard/export.csv')
        bulk_rows = self.rows(response)
        text = response.content.decode('utf-8-sig')
        self.assertNotIn('FOREIGN-SECRET', text)
        self.assertNotIn('Private notes', text)
        self.assertNotIn('PENDING-RESULT', text)
        self.assertNotIn(str(no_result.id), text)
        start = next(i for i, row in enumerate(bulk_rows) if row and row[0] == 'Session ID')
        summary = dict(zip(bulk_rows[start], bulk_rows[start + 1]))
        self.assertEqual(summary['Patient Code'], 'CURRENT')
        self.assertEqual(summary['Correct Attempts'], '3')
        self.assertEqual(summary['Levels Completed'], '2')
        self.assertIn('75.0%', summary['Clinician Review Summary'])
        for title in ['ROUND-BY-ROUND PERFORMANCE', 'ACCURACY BY LEVEL', 'RESPONSE TIME TREND',
                      'ATTENTION CONSISTENCY', 'MEMORY PERFORMANCE TREND', 'COMMON ERROR PATTERNS',
                      'PREVIOUS ASSESSMENT COMPARISON', 'RECENT ASSESSMENT HISTORY',
                      'PATIENT PROGRESS TREND', 'CLINICIAN NOTES']:
            records = self.table(bulk_rows, title)
            self.assertTrue(records, title)
            self.assertTrue(all(row['Session ID'] in {str(self.session.id), str(previous.id)} for row in records))
        self.assertEqual(len(self.table(bulk_rows, 'ATTEMPT-LEVEL DATA')), 5)

    def test_empty_exports_and_download_access_controls(self):
        self.client.force_login(self.other_user)
        self.assertEqual(self.client.get(f'/api/results/{self.session.id}/export.csv').status_code, 403)
        rows = self.rows(self.client.get('/dashboard/export.csv'))
        self.assertIn(['Total Records', '0'], rows)
        self.assertEqual(self.table(rows, 'ROUND-BY-ROUND PERFORMANCE'), [])
        self.assertEqual(self.table(rows, 'ATTEMPT-LEVEL DATA'), [])
        self.client.force_login(self.user)
        missing = self.make_session(self.profile, self.now, 'MISSING')
        self.assertEqual(self.client.get(f'/api/results/{missing.id}/export.csv').status_code, 404)
        self.client.logout()
        self.assertEqual(self.client.get(f'/api/results/{self.session.id}/export.csv').status_code, 302)
        self.assertEqual(self.client.get('/dashboard/export.csv').status_code, 302)
