import 'dart:convert';
import 'package:flutter_test/flutter_test.dart';
import 'package:family_health_edge_android/watch_bridge.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  tearDown(
    () => TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
        .setMockMethodCallHandler(BoardBridge.channel, null),
  );

  test(
    'raw SDK records with null value retain origin without a numeric cast',
    () async {
      TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
          .setMockMethodCallHandler(
            BoardBridge.channel,
            (call) async => jsonEncode(
              call.method == 'snapshot'
                  ? {
                      'pending': [
                        {
                          'device_id': 'watchA',
                          'metric': 'sdk_record',
                          'value': null,
                          'unit': 'vendor_defined',
                          'measured_at': '2026-11-05T08:00:00Z',
                          'sdk_payload': {'raw': 42},
                        },
                      ],
                    }
                  : {'command_id': 'sync', 'status': 'succeeded'},
            ),
          );
      final records = await YuchengWatchGateway().syncPendingHealthData();
      expect(records.single.values, isEmpty);
      expect(records.single.kind, 'sdk_record');
    },
  );

  test(
    'scan returns this scan results rather than all persisted devices',
    () async {
      TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
          .setMockMethodCallHandler(BoardBridge.channel, (call) async {
            return jsonEncode(switch (call.method) {
              'command' => {'command_id': 'scan-one', 'status': 'accepted'},
              'commandStatus' => {
                'command_id': 'scan-one',
                'status': 'succeeded',
              },
              'snapshot' => {
                'sdk': {
                  'last_scan_device_ids': ['new-watch'],
                },
                'devices': [
                  {
                    'device_id': 'old-offline-watch',
                    'name': 'previously saved',
                  },
                  {'device_id': 'new-watch', 'name': 'currently nearby'},
                ],
              },
              _ => throw StateError('unexpected native operation'),
            });
          });
      final devices = await YuchengWatchGateway().scan();
      expect(devices.map((device) => device.id), ['new-watch']);
    },
  );

  test(
    'accepted SDK command that later fails is surfaced as failure',
    () async {
      TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
          .setMockMethodCallHandler(BoardBridge.channel, (call) async {
            return jsonEncode(
              call.method == 'command'
                  ? {'command_id': 'connect-one', 'status': 'accepted'}
                  : {
                      'command_id': 'connect-one',
                      'status': 'failed',
                      'error_code': 'SDK_CONNECT_REJECTED',
                    },
            );
          });
      await expectLater(
        BoardBridge.command('connect', 'watch'),
        throwsStateError,
      );
    },
  );

  test(
    'disposing a gateway does not disconnect the foreground collector',
    () async {
      final calls = <String>[];
      TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
          .setMockMethodCallHandler(BoardBridge.channel, (call) async {
            calls.add(call.method);
            return '{}';
          });
      await YuchengWatchGateway().close();
      expect(calls, isEmpty);
    },
  );

  test(
    'sync preserves all normalized SDK metrics rather than relabeling them as heart rate',
    () async {
      TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
          .setMockMethodCallHandler(BoardBridge.channel, (call) async {
            return jsonEncode(switch (call.method) {
              'command' => {'command_id': 'sync', 'status': 'accepted'},
              'commandStatus' => {'command_id': 'sync', 'status': 'succeeded'},
              'snapshot' => {
                'pending': [
                  {
                    'metric': 'steps',
                    'value': 1234,
                    'unit': 'count',
                    'measured_at': '2026-10-31T08:00:00Z',
                  },
                  {
                    'metric': 'systolic_blood_pressure',
                    'value': 120,
                    'unit': 'mmHg',
                    'measured_at': '2026-10-31T08:00:00Z',
                  },
                ],
              },
              _ => throw StateError('unexpected native operation'),
            });
          });
      final records = await YuchengWatchGateway().syncPendingHealthData();
      expect(records.map((r) => r.kind), ['steps', 'systolic_blood_pressure']);
      expect(records.first.values, {'steps': 1234});
      expect(records.first.units, {'steps': 'count'});
    },
  );
}
