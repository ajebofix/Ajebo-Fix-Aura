"""Canonical professional inspection coverage; missing is never healthy."""
SYSTEMS = {
    'engine_status': 'Engine & lubrication',
    'transmission_status': 'Transmission & drivetrain',
    'suspension_status': 'Steering & suspension',
    'braking_status': 'Braking systems',
    'electrical_status': 'Electrical & electronic systems',
    'battery_status': 'Battery, starting & charging',
    'cooling_status': 'Cooling systems',
    'ac_status': 'Air conditioning',
    'bodywork_status': 'Bodywork, exterior & paint',
    'interior_status': 'Interior condition',
    'tyres_status': 'Wheels & tyres',
    'safety_status': 'Safety systems',
}
STATES = {
    'not_assessed': 'Not assessed', 'unable_to_assess': 'Unable to assess',
    'investigation_required': 'Further investigation required', 'healthy': 'Healthy',
    'monitoring': 'Monitoring required', 'attention': 'Attention required', 'critical': 'Critical',
}
UNKNOWN = {'not_assessed', 'unable_to_assess', 'investigation_required'}
BODY_AREAS = ('Front bumper', 'Rear bumper', 'Bonnet', 'Boot', 'Doors', 'Fenders', 'Roof', 'Side panels', 'Structural components', 'Paint condition', 'Corrosion', 'Dents / scratches / previous repairs', 'Interior trim', 'Exterior trim')
FINDING_TYPES = {'customer_reported': 'Customer-reported concern', 'verified': 'Verified finding', 'suspected': 'Suspected cause', 'confirmed': 'Confirmed diagnosis', 'pending': 'Pending investigation'}
EVIDENCE_KINDS = ('observation', 'dtc', 'measurement', 'scanner_report', 'photo', 'video', 'repair_history', 'customer_symptom', 'document', 'technician_observation', 'limitation')

def system_states(assessment):
    return {field: value if (value := getattr(assessment, field, None)) in STATES else 'not_assessed' for field in SYSTEMS}
