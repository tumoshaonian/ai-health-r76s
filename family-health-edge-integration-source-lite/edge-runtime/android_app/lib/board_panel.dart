import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'watch_bridge.dart';

/// Trusted local administration; remote clients will use the documented HTTPS API.
class BoardPanel extends StatefulWidget {
  const BoardPanel({super.key, this.labMode = false});
  final bool labMode;
  @override
  State<BoardPanel> createState() => _BoardPanelState();
}

class _BoardPanelState extends State<BoardPanel> {
  final _name = TextEditingController();
  Map<String, dynamic>? _snapshot;
  Map<String, dynamic>? _pairing;
  String? _selectedMember;
  String _message = '点击“授权并扫描手表”启动服务，再刷新板端数据。';
  bool _busy = false;
  Map<String, dynamic>? _analysis;

  Future<void> _run(Future<void> Function() operation) async {
    if (_busy) return;
    setState(() => _busy = true);
    try {
      await operation();
      final snapshot = await BoardBridge.invoke('snapshot');
      if (mounted) {
        setState(() {
          _snapshot = snapshot;
          _message = '已从板端服务刷新';
        });
      }
    } on PlatformException catch (error) {
      if (mounted) setState(() => _message = '操作未完成：${error.code}');
    } catch (_) {
      if (mounted) setState(() => _message = '板端操作失败，请检查服务状态');
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _authorize(String device, bool allowed) async {
    if (allowed) {
      final confirmed = await showDialog<bool>(
        context: context,
        builder: (context) => AlertDialog(
          title: const Text('确认持续采集入库'),
          content: const Text(
            '授权后，此设备当前绑定成员的新健康记录将持续保存在板子本地。此前的历史数据仍需逐条确认。可随时关闭此授权。',
          ),
          actions: [
            TextButton(
              onPressed: () => Navigator.pop(context, false),
              child: const Text('取消'),
            ),
            FilledButton(
              onPressed: () => Navigator.pop(context, true),
              child: const Text('确认授权'),
            ),
          ],
        ),
      );
      if (confirmed != true) return;
    }
    await _run(() async {
      await BoardBridge.invoke('authorizeCapture', {
        'device_id': device,
        'confirmed': allowed,
      });
    });
  }

  Future<void> _startLab() => _run(() async {
    await BoardBridge.invoke('start');
    for (var attempt = 0; attempt < 100; attempt++) {
      try {
        final state = await BoardBridge.invoke('snapshot');
        if (state['service_running'] == true) return;
      } on PlatformException catch (error) {
        if (error.code != 'SERVICE_STARTING' &&
            error.code != 'SERVICE_NOT_STARTED') {
          rethrow;
        }
      }
      await Future<void>.delayed(const Duration(milliseconds: 200));
    }
    throw StateError('SERVICE_START_TIMEOUT');
  });

  @override
  void dispose() {
    _name.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final members = (_snapshot?['members'] as List<dynamic>? ?? [])
        .cast<Map<String, dynamic>>();
    final devices = (_snapshot?['devices'] as List<dynamic>? ?? [])
        .cast<Map<String, dynamic>>();
    final pending = (_snapshot?['pending'] as List<dynamic>? ?? [])
        .cast<Map<String, dynamic>>();
    final selected = members.any((m) => m['member_id'] == _selectedMember)
        ? _selectedMember
        : null;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        const Divider(),
        const Text(
          '板端数据中心',
          style: TextStyle(fontSize: 20, fontWeight: FontWeight.bold),
        ),
        if (widget.labMode) ...[
          const Text('模拟器验收模式：模拟输入不会冒充真实手表数据；使用独立应用数据库。'),
          OutlinedButton(
            onPressed: _busy ? null : _startLab,
            child: const Text('启动接口服务（无需手表）'),
          ),
          const SelectableText('Apifox 地址：http://127.0.0.1:18101（需完成电脑端口转发）'),
        ],
        Text(
          widget.labMode && _snapshot == null
              ? '点击上方“启动接口服务”，然后刷新数据或生成配对码。'
              : _message,
        ),
        Wrap(
          spacing: 8,
          children: [
            OutlinedButton(
              onPressed: _busy ? null : () => _run(() async {}),
              child: const Text('刷新板端数据'),
            ),
            OutlinedButton(
              onPressed: _busy
                  ? null
                  : () => _run(() async {
                      _pairing = await BoardBridge.invoke('pairing', {
                        if (_selectedMember != null)
                          'member_id': _selectedMember,
                      });
                    }),
              child: const Text('生成两分钟管理员配对码'),
            ),
          ],
        ),
        if (_snapshot != null) ...[
          SelectableText(
            '终端：${_snapshot!['terminal_id']}\nHTTPS 端口：${_snapshot!['https_port']}\n证书 SHA-256：${_snapshot!['certificate_sha256']}',
          ),
          Text(
            '采集状态：${(_snapshot!['sdk'] as Map<String, dynamic>?)?['state']}',
          ),
        ],
        if (_pairing != null)
          SelectableText(
            '配对码：${_pairing!['code']}\n到期时间：${_pairing!['expires_at']}（使用后失效；过期请重新生成）',
          ),
        TextField(
          controller: _name,
          decoration: const InputDecoration(labelText: '新增家庭成员姓名'),
          maxLength: 64,
        ),
        TextButton(
          onPressed: _busy
              ? null
              : () => _run(() async {
                  await BoardBridge.invoke('createMember', {
                    'name': _name.text,
                  });
                  _name.clear();
                }),
          child: const Text('保存成员到板端'),
        ),
        if (members.isNotEmpty)
          DropdownButton<String>(
            value: selected,
            hint: const Text('选择手表所属成员'),
            items: members
                .map(
                  (m) => DropdownMenuItem(
                    value: m['member_id'] as String,
                    child: Text(m['name'] as String),
                  ),
                )
                .toList(),
            onChanged: _busy
                ? null
                : (value) => setState(() => _selectedMember = value),
          ),
        for (final device in devices)
          Padding(
            padding: const EdgeInsets.symmetric(vertical: 8),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text('${device['name']} · ${device['device_id']}'),
                Text(
                  '已绑定成员：${members.where((m) => m['member_id'] == device['member_id']).map((m) => m['name']).firstOrNull ?? '未绑定'}',
                ),
                TextButton(
                  onPressed: _busy || selected == null
                      ? null
                      : () => _run(() async {
                          await BoardBridge.invoke('bind', {
                            'device_id': device['device_id'] as String,
                            'member_id': selected,
                          });
                        }),
                  child: const Text('绑定到所选成员'),
                ),
                SwitchListTile(
                  contentPadding: EdgeInsets.zero,
                  title: const Text('已确认：持续采集并保存新数据'),
                  value: device['capture_authorized'] == true,
                  onChanged: _busy || device['member_id'] == null
                      ? null
                      : (value) =>
                            _authorize(device['device_id'] as String, value),
                ),
              ],
            ),
          ),
        Text('待确认数据：${pending.length} 条（最多保留 15 分钟，未确认不写入数据库）'),
        for (final record in pending.take(20))
          ListTile(
            contentPadding: EdgeInsets.zero,
            title: Text(
              '${record['metric']}：${record['value']} ${record['unit']} · ${record['measured_at']}',
            ),
            subtitle: Text(record['device_id'] as String),
            trailing: TextButton(
              onPressed: _busy || selected == null
                  ? null
                  : () => _run(() async {
                      await BoardBridge.invoke('confirm', {
                        'pending_id': record['pending_id'] as String,
                        'member_id': selected,
                      });
                    }),
              child: const Text('确认保存为所选成员'),
            ),
          ),
        const Divider(),
        for (final member in members) ...[
          Text('${member['name']} 的已保存数据'),
          for (final record
              in ((_snapshot?['latest_by_metric_by_member']
                              as Map<String, dynamic>?)?[member['member_id']]
                          as Map<String, dynamic>? ??
                      {})
                  .values)
            Text(
              '${record['metric']}：${record['value']} ${record['unit']} · ${record['measured_at']}',
            ),
        ],
        OutlinedButton(
          onPressed: _busy || selected == null
              ? null
              : () => _run(() async {
                  _analysis = await BoardBridge.invoke('analysis', {
                    'member_id': selected,
                  });
                }),
          child: const Text('生成所选成员报告'),
        ),
        if (_analysis != null && _analysis!['member_id'] == selected) ...[
          Text(
            '分析状态：${_analysis!['analysis_status']} · ${_analysis!['attention_level'] ?? '暂无可分析数据'}',
          ),
          Text('规则版本：${_analysis!['rule_version']}'),
          if (_analysis!['report_id'] != null)
            SelectableText('报告编号：${_analysis!['report_id']}'),
          for (final measurement
              in _analysis!['measurements'] as List<dynamic>? ?? [])
            Text(
              '${measurement['metric']}：${measurement['value']} ${measurement['unit']}\n提示：${measurement['triggers']}\n数据说明：${measurement['warnings']}',
            ),
          Text('当前规则未覆盖：${_analysis!['unsupported_metrics']}'),
          Text(_analysis!['disclaimer'] as String? ?? ''),
        ],
      ],
    );
  }
}
