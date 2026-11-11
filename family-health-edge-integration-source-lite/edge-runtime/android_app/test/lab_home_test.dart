import 'dart:convert';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:family_health_edge_android/main.dart';
import 'package:family_health_edge_android/watch_bridge.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  tearDown(
    () => TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
        .setMockMethodCallHandler(BoardBridge.channel, null),
  );
  testWidgets(
    'lab main screen starts the same service without requesting a watch',
    (tester) async {
      final operations = <String>[];
      TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
          .setMockMethodCallHandler(BoardBridge.channel, (call) async {
            operations.add(call.method);
            return jsonEncode(
              call.method == 'start'
                  ? {'status': 'starting'}
                  : {
                      'lab_mode': true,
                      'service_running': true,
                      'lab_http_port': 18101,
                      'members': [],
                      'devices': [],
                      'pending': [],
                      'sdk': {'state': 'lab_ready'},
                    },
            );
          });
      await tester.pumpWidget(const FamilyHealthEdgeApp(labMode: true));
      expect(find.textContaining('模拟器验收'), findsWidgets);
      await tester.tap(find.widgetWithText(OutlinedButton, '启动接口服务（无需手表）'));
      await tester.pumpAndSettle();
      expect(operations, contains('start'));
      expect(find.textContaining('http://127.0.0.1:18101'), findsOneWidget);
      expect(find.text('授权并扫描手表'), findsNothing);
    },
  );
}
