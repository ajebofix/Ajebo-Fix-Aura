"""APVAP - field observations stay distinct from canonical system judgments."""
import re
from datetime import datetime
from flask import abort, jsonify, render_template, request
from flask_login import current_user, login_required
from extensions import db
from evidence.models import VehicleEvidence
from services.assessment_field import Entry, editable, available
from services.assessment_systems import STATES, UNKNOWN

TYPES = ['Preliminary', 'Comprehensive', 'Targeted diagnosis', 'Bodywork & restoration',
         'Pre-purchase', 'Post-repair verification', 'Periodic review']
AREAS = {
    'Engine & lubrication': 'Oil level|Oil condition|External oil leaks|Consumption|Noise|Vibration|Mounts|Ventilation|Belts|Hoses|Fuel delivery|Intake|Exhaust|Oil pressure',
    'Transmission & drivetrain': 'Operation|Accessible fluid|Leaks|Shift quality|Driveshafts|CV joints|Differentials|Transfer case',
    'Steering': 'Assistance type|Effort|Rack|Column|Linkages|Free play|Hydraulics|Electrical assistance|Sensors|Steering DTCs',
    'Suspension': 'Bushings|Springs|Dampers|Ball joints|Arms|Mounts|Ride height|Air suspension',
    'Brakes': 'Pads|Discs|Hydraulic lines|Hoses|Calipers|Fluid|Parking brake|ABS|Electronic braking',
    'Electrical': 'Wiring|Connectors|Fuses|Modules|Network|Cluster|Lighting|Accessories',
    'Battery & charging': 'Condition|Voltage|Battery test|Terminals|Starter|Charging performance|Voltage drop',
    'Cooling': 'Coolant level|Condition|Radiator|Reservoir|Hoses|Fan|Temperature|Leaks|Pressure',
    'Climate': 'Airflow|Vent temperature|Controls|Compressor|Pressures|Performance',
    'Wheels & tyres': '|'.join(f'{pos} · {part}' for pos in ('Front left','Front right','Rear left','Rear right','Spare')
                        for part in ('Pressure','Tread','Wear','Age','Damage','Rim','TPMS')),
    'Interior': 'Seats|Upholstery|Dashboard|Controls|Windows|Doors|Trim|Water ingress|Odours|Electronics',
    'Bodywork': 'Front bumper|Bonnet|Windscreen|Roof|Rear glass|Boot or tailgate|Rear bumper|Trim|Structure|' +
                '|'.join(side+' '+part for side in ('Left','Right') for part in
                ('headlamp','fender','mirror','front door','rear door','quarter panel','skirt','glass','tail lamp','front wheel','rear wheel')),
    'Safety & ADAS': 'Seat belts|Airbags|SRS|Warning indicators|Cameras|Radar|Parking sensors|Driver assistance',
    'Electric drive': 'HV battery|Charging system|Thermal management|Electric drive',
}
AREAS = {k:v.split('|') for k,v in AREAS.items()}
STEPS = {
 'scope': 'Facilities|Powertrain|Body style|Installed equipment|Available equipment|Intake condition|Odometer|Safety screening|Testing restrictions',
 'concern': 'Priority|Reported symptom|Onset|Frequency|Severity|Operating conditions|Warnings|Previous diagnosis|Previous repairs and parts|Accident history|Flood history|Maintenance history|Usage|Expectations',
 'investigation': 'Concern or fault|Verification|Observed condition|Hypotheses|Suspected causes|Planned tests|Completed tests|Contradictory evidence|Eliminated causes|Confirmation basis|Confirmed diagnosis|Limitations|Outstanding work|Conclusion|Next actions',
 'measurement': 'Type|Value|Unit|Component|Location|Conditions|Equipment|Reference|Source|Interpretation',
 'scan': 'Phase|Code|Module|Manufacturer description|Code status|Freeze frame|Live data|Scanner|Scan time|Interpretation',
 'panel': 'Panel|Condition|Damage type|Location|Dimensions|Corrosion|Paint defects|Previous repairs|Gaps and alignment|Paint thickness|Structural concerns|Method|Materials|Finish|Durability|Limitations|Provider|Specialist',
 'road': 'Authorization|Suitable|Performed|Reason omitted|Conditions|Observations|Findings',
 'risk': 'Severity|Certainty|Safety impact|Reliability impact|Secondary damage|Urgency|Transport arrangements|Restrictions|Delay consequences|Recommendation',
 'verification': 'Treatment reference|Authorization reference|Work performed|Pre-repair findings|Post-repair findings|Residual concerns|Verification outcome|Follow-up',
 'handoff': 'Finding|Category|Treatment option|Priority|Description|Quantity|Specialist',
}
OPTIONS = {
 'Facilities':['Mobile','Workshop','Workshop with lift'], 'Powertrain':['Combustion','Hybrid','Plug-in hybrid','Electric'],
 'Body style':['Saloon','Coupe','SUV','Hatchback','Pickup','Van'], 'Priority':['Primary','Secondary','Essential','Optional'],
 'Phase':['Initial','Pre-repair','Post-repair'], 'Code status':['Active','Stored','Pending','Permanent','Unknown'],
 'Panel':AREAS['Bodywork'], 'Provider':['Ajebo Fix','Approved collaborator'],
 'Method':['Paint correction','Polishing','Paintless dent repair','Localized repair','Full-panel refinishing','Panel replacement','Complete refinishing'],
 'Severity':['Monitoring','Attention','Critical'], 'Certainty':['Reported','Suspected','Pending','Verified','Confirmed'],
 'Category':['Parts','Labour','Subcontracted services','Logistics'],'Treatment option':['A','B','C'],
 **{k:['Yes','No','Unknown'] for k in ('Authorization','Suitable','Performed')},
}
ITEMS = dict(STATES, not_applicable='Not applicable')
TITLES = dict(scope='Visit & safety',concern='Client interview',investigation='Investigation',
              measurement='Measurement',scan='Scanner record',panel='Restoration option',
              road='Road test',risk='Risk review',verification='Post-repair review',handoff='Estimate preparation')


def catalogue(scope):
    areas = {k:list(v) for k,v in AREAS.items()}
    if scope.get('Powertrain') == 'Combustion':
        areas.pop('Electric drive')
    if scope.get('Powertrain') == 'Electric':
        areas.pop('Engine & lubrication')
    if scope.get('Body style') == 'Coupe':
        areas['Bodywork'] = [v for v in areas['Bodywork'] if 'rear door' not in v]
    return {area:{f'pt-{list(AREAS).index(area)}-{AREAS[area].index(label)}':label
                  for label in parts} for area,parts in areas.items()}


def summary(rows):
    grid = catalogue(rows.get('scope', {}))
    applicable = assessed = excluded = 0
    sections = {}
    for area, parts in grid.items():
        done = 0
        for key in parts:
            state = rows.get(key, {}).get('State','not_assessed')
            if state == 'not_applicable':
                excluded += 1
                done += 1
                continue
            applicable += 1
            if state in STATES and state not in UNKNOWN:
                assessed += 1
                done += 1
        sections[area] = f'{done}/{len(parts)}'
    critical = any(r.get('State') == 'critical' or r.get('Severity') == 'Critical' for r in rows.values())
    observations = sum(bool(v.get('Observation', '').strip()) for k,v in rows.items() if k.startswith('pt-'))
    investigating = sum(v.get('State') == 'investigation_required' for k,v in rows.items() if k.startswith('pt-'))
    return dict(assessed=assessed, applicable=applicable, excluded=excluded, critical=critical, sections=sections,
                observations=observations, investigating=investigating)


def records(aid):
    return Entry.query.filter_by(assessment_id=aid,kind='protocol').order_by(Entry.id).all()


def safe_summary(aid):
    rows = records(aid)
    if not rows:
        return None
    values = {row.key:row.payload for row in rows}
    result = summary(values)
    result['attention'] = any(v.get('State')=='attention' or v.get('Severity')=='Attention' for v in values.values())
    result['monitoring'] = any(v.get('State')=='monitoring' or v.get('Severity')=='Monitoring' for v in values.values())
    labels = {key: f'{area} · {label}' for area,points in catalogue(values.get('scope', {})).items() for key,label in points.items()}
    result['lines'] = [dict(label=labels.get(r.key, TITLES.get(r.key.split('-')[0], 'Component observation')), text=r.payload['Client summary'],
                            date=r.updated_at.isoformat(), author=r.author_id)
                       for r in rows if r.payload.get('Client summary') and r.payload.get('Release') == 'yes']
    return result


@login_required
def protocol(assessment_id):
    a = editable(assessment_id)
    rows = records(a.id)
    values = {r.key:r.payload for r in rows}
    versions = {r.key:r.version for r in rows}
    grid = catalogue(values.get('scope', {}))
    if request.method == 'GET':
        evidence = [v for v in VehicleEvidence.query.filter_by(car_id=a.car_id, storage_state='available').all()
                    if available(v,a.car_id)]
        from models_professional_assessment import AssessmentFinding
        findings = AssessmentFinding.query.filter_by(assessment_id=a.id).all()
        from models import Consultation, VehicleAssessment
        prior = (VehicleAssessment.query.join(Consultation, Consultation.id==VehicleAssessment.consultation_id)
                 .filter(VehicleAssessment.car_id==a.car_id, Consultation.ownership_id==a.consultation.ownership_id,
                         VehicleAssessment.is_finalized.is_(True),VehicleAssessment.id!=a.id)
                 .order_by(VehicleAssessment.finalized_at.desc()).first())
        from services.assessment_systems import SYSTEMS, system_states
        changes = []
        if prior:
            before, now = system_states(prior),system_states(a)
            changes = [f'{name} · {STATES[before[key]]} → {STATES[now[key]]}' for key,name in SYSTEMS.items()
                       if before[key]!=now[key] and now[key] not in UNKNOWN and before[key] not in UNKNOWN]
        scope = values.get('scope',{})
        focus = set()
        for index,names in enumerate([['concern','risk'],list(TITLES)[1:-1],['investigation','measurement','scan'],
                ['panel'],['concern','panel','scan','road'],['verification','scan','road'],['measurement','risk']]):
            if scope.get(TYPES[index])=='yes':
                focus.update(names)
        return render_template('admin/assessment_protocol.html', a=a, changes=changes, focus=focus, grid=grid, values=values, versions=versions,
            types=TYPES, fields=STEPS, titles=TITLES, options=OPTIONS, states=ITEMS, counts=summary(values),
            evidence=evidence, findings=findings)
    obj = request.get_json(silent=True)
    if not isinstance(obj,dict):
        abort(400)
    key, data = obj.get('key'),obj.get('fields')
    if not isinstance(key,str) or not isinstance(data,dict) or len(data)>60:
        abort(400)
    group = key.split('-')[0]
    if group == 'pt':
        area = next((name for name,parts in grid.items() if key in parts),None)
        if not area:
            abort(409)
        allowed = ['State','Reason','Observation']
        if not isinstance(data.get('State'),str) or data.get('State') not in ITEMS:
            abort(400)
        if data['State']=='not_applicable' and not str(data.get('Reason','')).strip():
            return jsonify(message='Document why this item does not apply.'),422
        if area=='Electric drive' and data['State'] not in ('not_assessed','not_applicable','unable_to_assess'):
            return jsonify(message='Specialist testing locked until credentials and equipment are verified.'),403
    else:
        if group not in STEPS or (key!='scope' and not re.fullmatch(r'[a-z]+-[a-f0-9]{16}',key)):
            abort(400)
        allowed = STEPS[group].split('|')
        if group=='scan':
            allowed += ['Seal']
        if key=='scope':
            allowed += TYPES
    allowed += ['Evidence','Client summary','Release','Related']
    if any(k not in allowed or not isinstance(v,str) or len(v)>2000 or
           (k in OPTIONS and v and v not in OPTIONS[k]) for k,v in data.items()):
        abort(400)
    if data.get('Related') and data['Related'] not in values:
        abort(400)
    if data.get('Evidence'):
        ids=data['Evidence'].split(',')
        if len(ids)>16 or any(not re.fullmatch('[0-9]{1,9}',v) or not available(db.session.get(VehicleEvidence,int(v)),a.car_id) for v in ids):
            abort(400)
    if group=='panel' and data.get('Panel') and data['Panel'] not in grid['Bodywork'].values():
        return jsonify(message='Panel does not match the current body style.'),422
    if group=='road' and data.get('Performed')=='Yes' and (data.get('Authorization')!='Yes' or data.get('Suitable')!='Yes'):
        return jsonify(message='Document authorization and suitability before recording a performed test.'),422
    if group=='investigation' and data.get('Confirmed diagnosis') and not data.get('Confirmation basis','').strip():
        return jsonify(message='Record independent verification. A code alone cannot confirm a fault.'),422
    if group=='handoff':
        from models_professional_assessment import AssessmentFinding
        if not AssessmentFinding.query.filter_by(assessment_id=a.id,id=request_id(data.get('Finding'))).first():
            return jsonify(message='Select the related finding.'),422
        data.pop('Release',None)
    if group=='scan' and key in values and values[key].get('Seal')=='yes' and any(
            data.get(f,'') != values[key].get(f,'') for f in (*STEPS['scan'].split('|')[:-1],'Evidence')):
        return jsonify(message='Original scan preserved. Start a separate comparison scan.'),409
    if group=='scan' and key in values and values[key].get('Seal')=='yes':
        data['Seal']='yes'
    if group=='measurement' and not all(data.get(f,'').strip() for f in ('Reference','Source')):
        data['Interpretation']='Requires verification'
    row = next((r for r in rows if r.key==key),None)
    if obj.get('version') != versions.get(key,0):
        if not row or row.payload != data:
            return jsonify(message='Changed in another tab. Copy your notes and reload.'),409
    else:
        if not row:
            row=Entry(assessment_id=a.id,kind='protocol',key=key,version=0)
            db.session.add(row)
        row.author_id=current_user.id
        row.version+=1
        row.payload=data
        db.session.commit()
    values[key]=data
    return jsonify(version=row.version,counts=summary(values),interpretation=data.get('Interpretation'))


def request_id(value):
    return int(value) if value and re.fullmatch('[0-9]{1,9}',value) else None


def incorporate_coverage(risk, protocol):
    if not protocol:
        return risk
    risk = dict(risk)
    # No numeric risk score derived from partial inspection or component averages.
    risk['score'] = None
    if protocol['critical']:
        risk.update(level='critical',label='HIGH RISK - professional review required')
    elif protocol['attention'] and risk['level'] != 'critical':
        risk.update(level='attention',label='ATTENTION REQUIRED')
    elif risk['level'] not in ('critical','attention') and (not protocol['applicable'] or protocol['assessed'] < protocol['applicable']):
        risk.update(level='incomplete',label='PARTIAL INSPECTION - review limitations',incomplete=True)
    elif protocol['monitoring'] and risk['level']=='healthy':
        risk.update(level='monitoring',label='MONITORING REQUIRED')
    return risk
