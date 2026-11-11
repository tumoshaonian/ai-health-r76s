"""Bind executed household API 2.0 checks to the exact delivered APK/source files."""
from datetime import datetime, timezone
import hashlib,json,shutil
from pathlib import Path
import xml.etree.ElementTree as ET
import zipfile

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'acceptance/family-api-20261101'

def digest(path):
    with path.open('rb') as stream:checksum=hashlib.file_digest(stream,'sha256').hexdigest()
    return {'path':path.relative_to(ROOT).as_posix(),'bytes':path.stat().st_size,'sha256':checksum}

def main():
    suites=[]
    for path in sorted((ROOT/'android_app/build/board-core/test-results/test').glob('TEST-*.xml')):
        suite=ET.parse(path).getroot()
        suites.append({'suite':suite.attrib['name'],'timestamp':suite.attrib['timestamp'],
                       **{k:int(suite.attrib[k]) for k in ('tests','failures','errors','skipped')},
                       'cases':[case.attrib['name'] for case in suite.findall('testcase')]})
        target=OUT/'core-junit'/path.name;target.parent.mkdir(exist_ok=True);shutil.copy2(path,target)
    assert sum(s['tests'] for s in suites)==60 and all(s['failures']==s['errors']==s['skipped']==0 for s in suites)
    events=[e for line in (OUT/'flutter-tests.jsonl').read_text(encoding='utf-8-sig').splitlines() if line.strip() and isinstance(e:=json.loads(line),dict)]
    cases={e['test']['id']:e['test']['name'] for e in events if e['type']=='testStart' and not e['test']['name'].startswith('loading ') and e['test']['name'] not in ('(setUpAll)','(tearDownAll)')}
    done={e['testID']:e for e in events if e['type']=='testDone'}
    assert len(cases)==24 and all(done[k]['result']=='success' and not done[k]['skipped'] for k in cases)
    assert events[-1]['type']=='done' and events[-1]['success'] is True
    assert 'No issues found!' in (OUT/'flutter-analysis.txt').read_text(encoding='utf-8-sig')
    assert 'OK (6 tests)' in (OUT/'android-instrumentation-final.txt').read_text(encoding='utf-8-sig')
    live=json.loads((OUT/'live-api-checks.json').read_text(encoding='utf-8'))
    assert live['status']=='PASS' and len(live['checks'])==53 and all(live['checks'].values()) and live['temporary_sessions_revoked']
    upgrade=json.loads((OUT/'upgrade-final.json').read_text())
    assert upgrade['previous_members_preserved'] and upgrade['previous_measurements_preserved'] and upgrade['family_id_stable']
    assert len(upgrade['member_record_counts'])==4 and sum(upgrade['member_record_counts'].values())==58
    artifacts=[];models=json.loads((ROOT/'android_app/assets/asr_candidate.json').read_text())['model']
    native={};ns='{http://schemas.android.com/apk/res/android}'
    for flavor,abi,fgs in [('board','arm64-v8a','connectedDevice'),('lab','x86_64','dataSync')]:
        assert 'BUILD SUCCESSFUL' in (OUT/f'{flavor}-build.txt').read_text(encoding='utf-8-sig')
        signature=(OUT/f'{flavor}-signature.txt').read_text(encoding='utf-8-sig')
        assert 'Verified using v2 scheme (APK Signature Scheme v2): true' in signature and 'CN=Android Debug' in signature
        apk=ROOT/f'android_app/build/app/outputs/apk/{flavor}/debug/app-{flavor}-debug.apk'
        with zipfile.ZipFile(apk) as archive:
            entries=archive.namelist()
            abis=sorted({p.split('/')[1] for p in entries if p.startswith('lib/') and p.endswith('.so')});assert abis==[abi]
            sdk=any(b'Lcom/yucheng/ycbtsdk/YCBTClient;' in archive.read(p) for p in entries if p.endswith('.dex'))
            assert sdk==(flavor=='board') and any('libEcgAnaly' in p for p in entries)==(flavor=='board')
            for name,info in models['files'].items():
                entry='assets/flutter_assets/'+models['asset_prefix']+'/'+name
                assert archive.getinfo(entry).file_size==info['bytes']
                with archive.open(entry) as data:assert hashlib.file_digest(data,'sha256').hexdigest()==info['sha256']
            with archive.open('assets/flutter_assets/assets/health_rules.json') as data:
                assert hashlib.file_digest(data,'sha256').hexdigest()==digest(ROOT/'android_app/assets/health_rules.json')['sha256']
        manifest=ET.parse(ROOT/f'android_app/build/app/intermediates/merged_manifests/{flavor}Debug/process{flavor.title()}DebugManifest/AndroidManifest.xml').getroot();app=manifest.find('application')
        assert manifest.attrib[ns+'versionCode']=='4'
        assert manifest.attrib[ns+'versionName'].startswith('2.0.0-family-candidate')
        service=next(s for s in app.findall('service') if s.attrib[ns+'name'].endswith('.BoardService'))
        assert service.attrib[ns+'foregroundServiceType']==fgs and service.attrib[ns+'exported']=='false'
        assert app.attrib[ns+'allowBackup']==app.attrib[ns+'usesCleartextTraffic']=='false'
        native[flavor]={'abis':abis,'yucheng_packaged':sdk,'asr_assets_verified':len(models['files']),'version':manifest.attrib[ns+'versionName'],'package':manifest.attrib['package']}
        for original,suffix in [(apk,'debug.apk'),(ROOT/f'android_app/build/app/outputs/apk/androidTest/{flavor}/debug/app-{flavor}-debug-androidTest.apk','debug-androidTest.apk')]:
            target=OUT/f'family-health-{flavor}-{suffix}';shutil.copy2(original,target)
            assert digest(original)['sha256']==digest(target)['sha256'];artifacts.append(digest(target))
    old=json.loads((ROOT/'acceptance/emulator-lab-20261031/verification.json').read_text())
    for file in ['android_app/lib/health_rules.dart','android_app/assets/health_rules.json']:
        recorded=next((s['sha256'] for s in old['source_files'] if s['path']==file),None)
        if recorded is not None:assert digest(ROOT/file)['sha256']==recorded
    lock=json.loads((ROOT/'configs/board_dependency_lock.json').read_text(encoding='utf-8-sig'))
    assert len(lock['files'])==11
    for entry in lock['files']:
        path=ROOT.parents[2]/entry['path']
        with path.open('rb') as stream:assert hashlib.file_digest(stream,'sha256').hexdigest()==entry['sha256']
        assert path.stat().st_size==entry['bytes']
    sources=set()
    for folder in ['android_app/lib','android_app/test','android_app/android/app/src','android_app/board-core/src']:
        sources.update(p for p in (ROOT/folder).rglob('*') if p.is_file())
    for pattern in ['configs/board*.json','android_app/.run/*.xml','android_app/board-core/*.kts']:
        sources.update(ROOT.glob(pattern))
    for name in ['android_app/pubspec.yaml','android_app/pubspec.lock','android_app/assets/health_rules.json','android_app/assets/asr_candidate.json','android_app/android/app/build.gradle.kts','android_app/android/settings.gradle.kts','android_app/android/build.gradle.kts','android_app/build-board.ps1','android_app/test-device.ps1','android_app/connect-apifox.ps1','scripts/board_sbom.init.gradle','scripts/accept_family_api.py','scripts/generate_board_openapi.py','scripts/record_family_acceptance.py','docs/API_REFACTOR_20261101.md','docs/FAMILY_APIFOX_GUIDE.md','docs/FAMILY_API_HANDOFF.md']:
        sources.add(ROOT/name)
    sboms={};operations={}
    for flavor,name in [('board','board_sbom'),('lab','board_lab_sbom')]:
        assert 'BUILD SUCCESSFUL' in (OUT/f'sbom-{flavor}.txt').read_text(encoding='utf-8-sig')
        bom=json.loads((ROOT/f'configs/{name}.cdx.json').read_text());assert bom['bomFormat']=='CycloneDX'
        assert bom['metadata']['component']['version']=='2.0.0-family-candidate'
        sboms[flavor]={'components':len(bom['components']),'license_review_complete':False}
        spec=json.loads((ROOT/f'configs/{"board" if flavor=="board" else "board_lab"}_openapi.json').read_text())
        assert spec['info']['version']=='2.0.0'
        assert not any('/summary' in p or '/trends' in p or '/analysis' in p for p in spec['paths'])
        operations[flavor]={'paths':len(spec['paths']),'operations':sum(len(p) for p in spec['paths'].values())}
    evidence=[digest(OUT/name) for name in ['board-build.txt','lab-build.txt','board-signature.txt','lab-signature.txt','flutter-tests.jsonl','flutter-analysis.txt','android-instrumentation-final.txt','live-api-checks.json','upgrade-before.json','upgrade-final.json','sbom-board.txt','sbom-lab.txt']]
    report={'recorded_at':datetime.now(timezone.utc).isoformat(),'scope':'HOUSEHOLD_API_2_DEBUG_ENGINEERING_CANDIDATE','contract_version':'2.0.0','core_tests':suites,'flutter_tests':{'passed':len(cases),'cases':list(cases.values())},'flutter_analysis_issues':0,'android_tests':{'passed':6,'environment':'Android API35 x86_64 emulator; not R76S','runner':'explicit classes; default legacy runner discovery previously hit Android startup ANR'},'live_main_program_api':live,'upgrade':upgrade,'artifacts':artifacts,'packaging':native,'source_files':[digest(p) for p in sorted(sources)],'evidence':evidence,'runtime_sbom':sboms,'openapi':operations,'original_rule_engine_sha256':digest(ROOT/'android_app/lib/health_rules.dart')['sha256'],'board_hardware_verified':False,'watch_verified':False,'phone_tv_integrated':False,'product_release_allowed':False,'limitations':['SDK callback shapes/units/device support still require physical watch verification','Real R76S lifecycle, BLE reconnection and long-run stability not exercised','Original rules do not use profile/history as independent factors and provide no validated overall score','Alerts are generated with reports; no new periodic report scheduler']}
    (OUT/'verification.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps({'core':60,'flutter':24,'android':6,'live_api':53,'preserved_members':4,'preserved_records':58,'artifacts':artifacts,'sbom':sboms},ensure_ascii=False,indent=2))

if __name__=='__main__':main()
