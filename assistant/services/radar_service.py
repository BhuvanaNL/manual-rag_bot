import re
from collections import defaultdict
from datetime import timedelta
from django.utils import timezone
from manuals.models import Machine
from assistant.models import QuestionLog, QuestionStatus

def normalize_question_text(text: str) -> str:
    """Normalizes question for clustering/grouping: lowercase, strip punctuation, collapse whitespace."""
    if not text:
        return ""
    t = text.lower()
    t = re.sub(r'[^\w\s]', '', t)
    t = re.sub(r'\s+', ' ', t).strip()
    return t

def compute_radar_metrics(date_from=None, date_to=None):
    """
    Computes real-time Knowledge Gap Radar statistics from QuestionLog.
    """
    qs = QuestionLog.objects.select_related('machine').all()

    if date_from:
        qs = qs.filter(created_at__date__gte=date_from)
    if date_to:
        qs = qs.filter(created_at__date__lte=date_to)

    total_count = qs.count()
    answered_count = qs.filter(status=QuestionStatus.ANSWERED).count()
    unanswered_count = qs.filter(status=QuestionStatus.INSUFFICIENT_EVIDENCE).count()

    answer_rate = round((answered_count / total_count * 100), 1) if total_count > 0 else 0.0

    # Per-machine statistics
    machines = Machine.objects.all().order_by('machine_id')
    per_machine_data = []

    for m in machines:
        m_qs = qs.filter(machine=m)
        m_tot = m_qs.count()
        m_ans = m_qs.filter(status=QuestionStatus.ANSWERED).count()
        m_unans = m_qs.filter(status=QuestionStatus.INSUFFICIENT_EVIDENCE).count()
        m_rate = round((m_ans / m_tot * 100), 1) if m_tot > 0 else 0.0

        per_machine_data.append({
            'machine_id': m.machine_id,
            'machine_name': m.name,
            'total': m_tot,
            'answered': m_ans,
            'unanswered': m_unans,
            'answer_rate': m_rate
        })

    # Repeated unanswered documentation gaps
    unanswered_logs = qs.filter(status=QuestionStatus.INSUFFICIENT_EVIDENCE).order_by('-created_at')
    unanswered_groups = defaultdict(lambda: {'count': 0, 'raw_question': '', 'machine_id': '', 'machine_name': '', 'last_asked': None})

    for log in unanswered_logs:
        norm_q = normalize_question_text(log.question)
        group_key = f"{log.machine.machine_id}:{norm_q}"
        grp = unanswered_groups[group_key]
        grp['count'] += 1
        if not grp['raw_question']:
            grp['raw_question'] = log.question
            grp['machine_id'] = log.machine.machine_id
            grp['machine_name'] = log.machine.name
            grp['last_asked'] = log.created_at.strftime('%Y-%m-%d %H:%M')

    top_unanswered = sorted(unanswered_groups.values(), key=lambda x: x['count'], reverse=True)[:10]

    # Frequently asked questions overall
    all_groups = defaultdict(lambda: {'count': 0, 'raw_question': '', 'machine_name': '', 'answered': 0, 'unanswered': 0})
    for log in qs.order_by('-created_at'):
        norm_q = normalize_question_text(log.question)
        group_key = f"{log.machine.machine_id}:{norm_q}"
        grp = all_groups[group_key]
        grp['count'] += 1
        if not grp['raw_question']:
            grp['raw_question'] = log.question
            grp['machine_name'] = log.machine.name
        if log.status == QuestionStatus.ANSWERED:
            grp['answered'] += 1
        else:
            grp['unanswered'] += 1

    top_frequent = sorted(all_groups.values(), key=lambda x: x['count'], reverse=True)[:10]

    # Daily trend for the last 14 days
    today = timezone.now().date()
    fourteen_days_ago = today - timedelta(days=13)
    daily_stats = {fourteen_days_ago + timedelta(days=i): {'answered': 0, 'unanswered': 0} for i in range(14)}

    trend_qs = qs.filter(created_at__date__gte=fourteen_days_ago)
    for log in trend_qs:
        log_date = log.created_at.date()
        if log_date in daily_stats:
            if log.status == QuestionStatus.ANSWERED:
                daily_stats[log_date]['answered'] += 1
            else:
                daily_stats[log_date]['unanswered'] += 1

    daily_trends = [
        {
            'date': d.strftime('%b %d'),
            'answered': daily_stats[d]['answered'],
            'unanswered': daily_stats[d]['unanswered'],
            'total': daily_stats[d]['answered'] + daily_stats[d]['unanswered']
        }
        for d in sorted(daily_stats.keys())
    ]

    return {
        'totals': {
            'total_questions': total_count,
            'answered': answered_count,
            'unanswered': unanswered_count,
            'answer_rate': answer_rate
        },
        'per_machine': per_machine_data,
        'top_unanswered': top_unanswered,
        'frequently_asked': top_frequent,
        'daily_trends': daily_trends
    }

