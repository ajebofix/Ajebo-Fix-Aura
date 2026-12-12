from services.assessment_systems import UNKNOWN, system_states


def calculate_assessment_risk(assessment):
    states = list(system_states(assessment).values())
    unknown = sum(state in UNKNOWN for state in states)
    score = min(100, sum({'critical': 30, 'attention': 15, 'monitoring': 5}.get(state, 0) for state in states) + len(assessment.risks) * 10)
    if 'critical' in states or score >= 80:
        level, label = 'critical', 'HIGH RISK'
    elif 'attention' in states or score >= 40:
        level, label = 'attention', 'ATTENTION REQUIRED'
    elif unknown:
        level, label = 'incomplete', 'RISK NOT FULLY ASSESSED'
    elif 'monitoring' in states or score:
        level, label = 'monitoring', 'MONITORING REQUIRED'
    else:
        level, label = 'healthy', 'LOW RISK'
    return {'score': None if unknown else score, 'known_risk_score': score, 'level': level, 'label': label, 'assessed': len(states) - unknown, 'total': len(states), 'incomplete': bool(unknown)}
