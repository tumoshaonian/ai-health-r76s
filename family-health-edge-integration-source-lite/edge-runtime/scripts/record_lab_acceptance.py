"""Bind current board/lab artifacts to executed emulator and host evidence."""
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import shutil
import xml.etree.ElementTree as ET
import zipfile

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'acceptance/emulator-lab-20261031'

def digest(path):
    with path.open('rb') as stream:
        checksum=hashlib.file_digest(stream,'sha256').hexdigest()
    return {'path':path.relative_to(ROOT).as_posix(), 'bytes':path.stat().st_size,'sha256':checksum}

def main():
    suites=[]
    for path in sorted((ROOT/'android_app/build/board-core/test-results/test').glob('TEST-*.xml')):
        suite=ET.parse(path).getroot()
        suites.append({'suite':suite.attrib['name'],**{k:int(suite.attrib[k]) for k in ('tests','failures','errors','skipped')}})
        target=OUT/'core-junit'/path.name
        target.parent.mkdir(exist_ok=True);shutil.copy2(path,target)
    assert sum(s['tests'] for s in suites)==28 and all(s['failures']==s['errors']==s['skipped']==0 for s in suites)
    events=[e for line in (OUT/'flutter-tests.jsonl').read_text().splitlines() if line.strip() and isinstance(e:=json.loads(line),dict)]
    cases={e['test']['id']:e['test']['name'] for e in events if e['type']=='testStart' and not e['test']['name'].startswith('loading ') and e['test']['name'] not in ('(setUpAll)','(tearDownAll)')}
    done={e['testID']:e for e in events if e['type']=='testDone'}
    assert len(cases)==23 and all(done[k]['result']=='success' and not done[k]['skipped'] for k in cases)
    assert events[-1]['type']=='done' and events[-1]['success'] is True
    assert 'No issues found!' in (OUT/'flutter-analysis.txt').read_text()
    assert 'OK (4 tests)' in (OUT/'android-instrumentation.txt').read_text()
    live=json.loads((OUT/'live-api-checks.json').read_text())
    assert live['status']=='PASS' and len(live['checks'])==13 and all(live['checks'].values())
    artifacts=[]
    ns='{http://schemas.android.com/apk/res/android}'
    models=json.loads((ROOT/'android_app/assets/asr_candidate.json').read_text())['model']
    for flavor,abi,fgs in [('board','arm64-v8a','connectedDevice'),('lab','x86_64','dataSync')]:
        assert 'BUILD SUCCESSFUL' in (OUT/f'{flavor}-build.txt').read_text()
        signature=(OUT/f'{flavor}-signature.txt').read_text()
        assert 'Verified using v2 scheme (APK Signature Scheme v2): true' in signature
        apk=ROOT/f'android_app/build/app/outputs/apk/{flavor}/debug/app-{flavor}-debug.apk'
        with zipfile.ZipFile(apk) as archive:
            entries=archive.namelist()
            abis=sorted({p.split('/')[1] for p in entries if p.startswith('lib/') and p.endswith('.so')})
            assert abis==[abi]
            dex=b''.join(archive.read(p) for p in entries if p.endswith('.dex'))
            assert (b'Lcom/yucheng/ycbtsdk/YCBTClient;' in dex)==(flavor=='board')
            assert any('libEcgAnaly' in p for p in entries)==(flavor=='board')
            for name,info in models['files'].items():
                data=archive.read('assets/flutter_assets/'+models['asset_prefix']+'/'+name)
                assert len(data)==info['bytes'] and hashlib.sha256(data).hexdigest()==info['sha256']
        manifest=ET.parse(ROOT/f'android_app/build/app/intermediates/merged_manifests/{flavor}Debug/process{flavor.title()}DebugManifest/AndroidManifest.xml').getroot()
        app=manifest.find('application')
        service=next(s for s in app.findall('service') if s.attrib[ns+'name'].endswith('.BoardService'))
        assert service.attrib[ns+'foregroundServiceType']==fgs and service.attrib[ns+'exported']=='false'
        assert app.attrib[ns+'allowBackup']==app.attrib[ns+'usesCleartextTraffic']=='false'
        for original,suffix in [(apk,'debug.apk'),(ROOT/f'android_app/build/app/outputs/apk/androidTest/{flavor}/debug/app-{flavor}-debug-androidTest.apk','debug-androidTest.apk')]:
            target=OUT/f'family-health-{flavor}-{suffix}'
            shutil.copy2(original,target)
            assert digest(original)['sha256']==digest(target)['sha256']
            artifacts.append(digest(target))
    sources=[]
    for folder in ['android_app/lib','android_app/test','android_app/android/app/src','android_app/board-core/src']:
        sources.extend(digest(p) for p in sorted((ROOT/folder).rglob('*')) if p.is_file())
    for pattern in ['configs/board*.json','android_app/.run/*.xml','scripts/*lab*.py']:
        sources.extend(digest(p) for p in sorted(ROOT.glob(pattern)))
    for name in ['android_app/android/app/build.gradle.kts','android_app/build-board.ps1','android_app/connect-apifox.ps1','scripts/board_sbom.init.gradle']:
        sources.append(digest(ROOT/name))
    sboms={}
    for flavor,name in [('board','board_sbom'),('lab','board_lab_sbom')]:
        assert 'BUILD SUCCESSFUL' in (OUT/f'sbom-{flavor}.txt').read_text()
        bom=json.loads((ROOT/f'configs/{name}.cdx.json').read_text())
        assert bom['bomFormat']=='CycloneDX'
        sboms[flavor]={'components':len(bom['components']),'license_review_complete':False}
    evidence=[digest(OUT/name) for name in ['board-build.txt','lab-build.txt','board-signature.txt','lab-signature.txt',
              'flutter-tests.jsonl','flutter-analysis.txt','android-instrumentation.txt','live-api-checks.json','sbom-board.txt','sbom-lab.txt']]
    report={'recorded_at':datetime.now(timezone.utc).isoformat(),'scope':'UNIFIED_ANDROID_BOARD_AND_EMULATOR_LAB_DEBUG',
            'core_tests':suites,'flutter_tests':{'passed':len(cases),'cases':list(cases.values())},'flutter_analysis_issues':0,
            'android_tests':{'passed':4,'environment':'Android API35 x86_64 emulator; not R76S'},
            'live_main_program_api':live,'artifacts':artifacts,'source_files':sources,'evidence':evidence,'runtime_sbom':sboms,
            'board_hardware_verified':False,'watch_verified':False,'phone_tv_integrated':False,'product_release_allowed':False,
            'limitations':['R76S BLE and vendor field semantics','real ASR microphone execution','board reboot and long-run stability'],
            'tls_migration':'HTTPS alias v2 changes fingerprint; records AES alias remains v1'}
    (OUT/'verification.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps({'core':28,'flutter':len(cases),'android_emulator':4,'live_api':len(live['checks']),'artifacts':artifacts},ensure_ascii=False,indent=2))

if __name__=='__main__':main()
