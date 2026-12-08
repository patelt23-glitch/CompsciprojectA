"""CSV tables for the same report data rendered by the results dashboard."""
from statistics import mean, median, pstdev
import json


def _table(writer, title, headers, reports, rows, include_session):
    writer.writerow([title])
    prefix = ['Session ID', 'Patient Code'] if include_session else []
    writer.writerow(prefix + headers)
    for report in reports:
        session = report['session']
        identifiers = [str(session.id), session.patient_code] if include_session else []
        for row in rows(report):
            writer.writerow(identifiers + list(row))
    writer.writerow([])

def build_performance_summary(all_rounds):
    attempts = [
        attempt
        for assessment_round in all_rounds
        if not assessment_round.is_practice
        for attempt in assessment_round.attempts.all()
    ]

    total = len(attempts)
    correct = sum(1 for attempt in attempts if attempt.is_correct)
    incorrect = total - correct

    response_times = [
        attempt.response_latency_ms / 1000
        for attempt in attempts
        if attempt.response_latency_ms is not None
    ]

    return {
        'total_attempts': total,
        'correct_attempts': correct,
        'incorrect_attempts': incorrect,
        'accuracy': round(correct / total * 100, 2) if total else 0,
        'average_response': round(mean(response_times), 3) if response_times else None,
        'median_response': round(median(response_times), 3) if response_times else None,
        'fastest_response': round(min(response_times), 3) if response_times else None,
        'slowest_response': round(max(response_times), 3) if response_times else None,
        'response_variation': round(pstdev(response_times), 3) if response_times else None,
    }

def _round_rows(report):
    for row in report['rounds_breakdown']:
        yield [
            row['round_number'], row['title'], row['pair_count'], row['card_count'],
            row['correct'], row['mistakes'], f"{row['accuracy']:.1f}",
            f"{row['avg_latency_sec']:.2f}", row['mode'], row['is_practice'],
            not row['is_practice'], row['total_attempts'],
            f"{row['fastest_latency_sec']:.2f}" if row['fastest_latency_sec'] is not None else '',
            f"{row['slowest_latency_sec']:.2f}" if row['slowest_latency_sec'] is not None else '',
            f"{row['study_time_sec']:.3f}", f"{row['completion_time_sec']:.3f}",
            'Practice' if row['is_practice'] else f"Round {row['round_number']}",
            f"{row['correct']} / {row['total_attempts']}", row['completion_time_str'],
        ]


def _attempt_rows(report):
    session = report['session']
    for assessment_round in report['all_rounds']:
        for attempt in assessment_round.attempts.all():
            yield [
                str(session.id), session.patient_code,
                session.participant_id or session.patient_code, session.difficulty,
                assessment_round.round_number, assessment_round.mode,
                assessment_round.is_practice, not assessment_round.is_practice,
                attempt.attempt_number, json.dumps(attempt.selected_cards),
                attempt.target_shape, attempt.is_correct, attempt.response_latency_ms,
                f"{attempt.response_latency_ms / 1000:.3f}", attempt.created_at.isoformat(),
            ]


def _comparison_rows(report):
    comparison = report['progress_comparison']
    if not comparison:
        yield ['', '', '', '', '', '', '',
               'No previous completed assessment is available for this participant yet.']
        return
    previous_session = comparison['previous_session']
    previous = comparison['previous_result']
    current = report['result']
    values = [
        ['Accuracy', previous.accuracy_percent, current.accuracy_percent,
         comparison['accuracy_change'], 'percentage points'],
        ['Mistakes', previous.mistakes, current.mistakes,
         comparison['mistakes_change'], 'mistakes'],
        ['Average Response Time', previous.avg_latency_ms, current.avg_latency_ms,
         comparison['response_change_ms'], 'milliseconds'],
        ['Completion Time', previous.completion_time_ms, current.completion_time_ms,
         comparison['completion_change_ms'], 'milliseconds'],
    ]
    for row in values:
        yield row + [str(previous_session.id),
                     previous_session.completed_at.isoformat() if previous_session.completed_at else '',
                     'Previous assessment available']


def _history_rows(report):
    for session in report['history_sessions']:
        result = session.result
        yield [str(session.id), session.completed_at.isoformat() if session.completed_at else '',
               f'{result.accuracy_percent:.1f}', result.mistakes,
               result.avg_latency_ms, f'{result.avg_latency_ms / 1000:.2f}',
               result.completion_time_ms]


def write_result_details(writer, reports, include_session=False):
    """Write readable chart-source tables; bulk tables identify each assessment."""

    _table(writer, 'PATIENT PERFORMANCE SUMMARY', [
        'Total Scored Attempts',
        'Correct Attempts',
        'Incorrect Attempts',
        'Overall Accuracy (%)',
        'Average Response Time (seconds)',
        'Median Response Time (seconds)',
        'Fastest Response Time (seconds)',
        'Slowest Response Time (seconds)',
        'Response Time Variation (seconds)',
        'Completion Time Including All Rounds (milliseconds)',
    ], reports, lambda report: [[
        report['performance_summary']['total_attempts'],
        report['performance_summary']['correct_attempts'],
        report['performance_summary']['incorrect_attempts'],
        report['performance_summary']['accuracy'],
        report['performance_summary']['average_response'],
        report['performance_summary']['median_response'],
        report['performance_summary']['fastest_response'],
        report['performance_summary']['slowest_response'],
        report['performance_summary']['response_variation'],
        report['result'].completion_time_ms,
    ]], include_session)
    _table(writer, 'CLINICIAN REVIEW SUMMARY', ['Observation'], reports,
           lambda report: ([item] for item in report['review_summary']), include_session)
    _table(writer, 'ROUND-BY-ROUND PERFORMANCE', [
        'Round', 'Description', 'Pairs', 'Cards', 'Correct Attempts', 'Mistakes',
        'Accuracy (%)', 'Average Response Time (seconds)', 'Mode', 'Is Practice',
        'Included in Clinical Score', 'Total Attempts', 'Fastest Response Time (seconds)',
        'Slowest Response Time (seconds)', 'Study Time (seconds)',
        'Estimated Completion Time (seconds)', 'Level', 'Correct / Total',
        'Completion Time (display)',
    ], reports, _round_rows, include_session)
    _table(writer, 'ACCURACY BY LEVEL', [
        'Level', 'Description', 'Accuracy (%)', 'Average Response Time (seconds)',
        'Correct Attempts', 'Total Attempts',
    ], reports, lambda report: (
        [row['label'], row['title'], f"{row['accuracy']:.1f}",
         f"{row['avg_latency_sec']:.2f}", row['correct'], row['total']]
        for row in report['round_comparison_charts']
    ), include_session)
    _table(writer, 'RESPONSE TIME TREND', [
        'Scored Attempt Sequence', 'Round', 'Response Time (seconds)', 'Is Correct', 'Target Shape',
    ], reports, lambda report: (
        [row['question'], row['round_number'], f"{row['latency_sec']:.2f}",
         row['is_correct'], row['target_shape']] for row in report['questions_trend']
    ), include_session)
    _table(writer, 'ATTENTION CONSISTENCY', [
        'Label', 'Score', 'Response Time Variation (seconds)', 'Description',
    ], reports, lambda report: [[
        report['attention']['label'], report['attention']['score'],
        report['attention']['variation_sec'], report['attention']['subtext'],
    ]], include_session)
    _table(writer, 'MEMORY PERFORMANCE TREND', [
        'Change Across Levels (percentage points)', 'Description',
    ], reports, lambda report: [[
        report['memory']['change_percent'], report['memory']['description'],
    ]], include_session)
    _table(writer, 'COMMON ERROR PATTERNS', ['Error Pattern', 'Mistakes', 'Share of Errors (%)'],
           reports, lambda report: (
               [row['name'], row['count'], row['pct']] for row in report['shape_error_items']
           ), include_session)
    _table(writer, 'PREVIOUS ASSESSMENT COMPARISON', [
        'Metric', 'Previous', 'Current', 'Change', 'Unit', 'Previous Session ID',
        'Previous Date Completed (ISO 8601)', 'Comparison Status',
    ], reports, _comparison_rows, include_session)
    _table(writer, 'RECENT ASSESSMENT HISTORY', [
        'History Session ID', 'Date Completed (ISO 8601)', 'Accuracy (%)', 'Mistakes',
        'Average Response Time (milliseconds)', 'Average Response Time (seconds)',
        'Completion Time (milliseconds)',
    ], reports, _history_rows, include_session)
    _table(writer, 'PATIENT PROGRESS TREND', [
        'History Session ID', 'Date Label', 'Accuracy (%)', 'Average Response Time (seconds)', 'Mistakes',
    ], reports, lambda report: (
        [str(session.id), row['date'], row['accuracy'], row['response_sec'], row['mistakes']]
        for session, row in zip(report['history_sessions'], report['progress_chart'])
    ), include_session)
    _table(writer, 'ATTEMPT-LEVEL DATA', [
        'Session ID', 'Patient Code', 'Participant ID', 'Difficulty', 'Round', 'Mode',
        'Is Practice', 'Included in Clinical Score', 'Attempt Number', 'Selected Cards (JSON)',
        'Target Shape', 'Is Correct', 'Response Time (milliseconds)',
        'Response Time (seconds)', 'Recorded At (ISO 8601)',
    ], reports, _attempt_rows, False)
    _table(writer, 'CLINICIAN NOTES', ['Notes'], reports,
           lambda report: [[report['result'].clinician_notes or 'No notes recorded']], include_session)
