"""Trusted USB factory/debug helper. Does not print code, hotspot password or Tokens."""
import argparse,json,pathlib,subprocess,time

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=['export','recovery'])
    parser.add_argument('--serial',required=True,help='Explicit adb device serial')
    parser.add_argument('--adb',default='adb')
    parser.add_argument('--package',default='com.familyhealth.edge.terminal')
    parser.add_argument('--output',type=pathlib.Path,help='Private factory-label JSON output; required for export')
    parser.add_argument('--qr-payload',type=pathlib.Path,help='Private UTF-8 QR payload for the label printer, without pairing code')
    args=parser.parse_args()
    if args.action=='export' and args.output is None:parser.error('--output is required for export')
    if args.qr_payload is not None and args.action!='export':parser.error('--qr-payload requires export')
    if args.qr_payload is not None and (args.qr_payload.exists() or args.qr_payload.resolve()==args.output.resolve()):
        parser.error('--qr-payload must be a separate new file')
    def adb(*arguments,check=True):
        return subprocess.run([args.adb,'-s',args.serial,*arguments],check=check,capture_output=True,timeout=30)
    component=args.package+'/com.familyhealth.edge.terminal.BoardSetupReceiver'
    if args.action=='export':
        if args.output.exists():parser.error('Output already exists; select a new private file to avoid overwriting a label')
        adb('shell','run-as',args.package,'rm','-f','files/factory-label.json')
    action='com.familyhealth.edge.'+('FACTORY_EXPORT' if args.action=='export' else 'OPEN_RECOVERY')
    response=adb('shell','am','broadcast','-n',component,'-a',action).stdout.decode('utf-8','replace')
    if 'Permission Denial' in response or 'SecurityException' in response:raise RuntimeError('USB shell lacks the required DUMP permission')
    if args.action=='recovery':print('已请求本机打开 5 分钟恢复窗口；需机身 code 和恢复 API 完成恢复。');return
    for _ in range(60):
        value=adb('exec-out','run-as',args.package,'cat','files/factory-label.json',check=False)
        if value.returncode==0:
            try:material=json.loads(value.stdout)
            except (ValueError,UnicodeError):time.sleep(1);continue
            qr_fields=('terminal_id','ap_ssid','ap_password','certificate_sha256','setup_key')
            if not all(material.get(k) for k in ('code',*qr_fields)):raise RuntimeError('Factory material incomplete; do not print a label')
            args.output.parent.mkdir(parents=True,exist_ok=True)
            with args.output.open('x',encoding='utf-8') as file:json.dump(material,file,ensure_ascii=False,indent=2)
            if args.qr_payload is not None:
                payload={'type':'family-health-setup-v1',**{field:material[field] for field in qr_fields}}
                args.qr_payload.parent.mkdir(parents=True,exist_ok=True)
                with args.qr_payload.open('x',encoding='utf-8') as file:json.dump(payload,file,separators=(',',':'))
            adb('shell','run-as',args.package,'rm','files/factory-label.json')
            print('出厂材料已保存到指定私有文件；请用于标签制作，勿提交源码或发送日志。');return
        time.sleep(1)
    raise RuntimeError('No factory material; confirm service start and USB privileges. Release requires vendor factory access, not run-as.')

if __name__=='__main__':main()
