import 'dart:convert';
import 'package:flutter/services.dart';

const int maxWatchSamplesPerSync = 1000;

final class WatchDevice {
  const WatchDevice({required this.id, required this.name, this.rssi});
  final String id;
  final String name;
  final int? rssi;
}

final class PendingWatchRecord {
  const PendingWatchRecord({
    required this.kind,
    required this.capturedAtSeconds,
    required this.values,
    required this.units,
    this.deviceId,
    this.pendingId,
    this.sdkPayload,
  });
  final String kind;
  final int capturedAtSeconds;
  final Map<String, num> values;
  final Map<String, String> units;
  final String? deviceId;
  final String? pendingId;
  final Map<String, dynamic>? sdkPayload;
  bool get requiresConfirmation => true;
  String get source => 'wearable_sdk';
}

abstract interface class WatchGateway {
  Future<void> initialize();
  Future<List<WatchDevice>> scan({int seconds = 6});
  Future<bool> connect(String deviceId);
  Future<List<PendingWatchRecord>> syncPendingHealthData({String? deviceId});
  Future<void> close();
}

final class BlePermissionGateway {
  const BlePermissionGateway();
  static const MethodChannel _channel = MethodChannel(
    'com.familyhealth.edge/ble_permissions',
  );
  Future<bool> isGranted() async =>
      await _channel.invokeMethod<bool>('isGranted') ?? false;
  Future<bool> request() async =>
      await _channel.invokeMethod<bool>('request') ?? false;
}

/// Native Android service is the only owner of the vendor SDK and BLE connection.
final class BoardBridge {
  static const MethodChannel channel = MethodChannel(
    'com.familyhealth.edge/board',
  );
  static Future<Map<String, dynamic>> invoke(
    String method, [
    Map<String, Object?>? arguments,
  ]) async {
    final raw = await channel.invokeMethod<String>(method, arguments);
    if (raw == null) throw StateError('Empty board response');
    return jsonDecode(raw) as Map<String, dynamic>;
  }

  static Future<Map<String, dynamic>> command(
    String type, [
    String? deviceId,
  ]) async {
    final result = await invoke('command', {
      'type': type,
      'device_id': deviceId,
    });
    for (var attempt = 0; attempt < 1240; attempt++) {
      final status = await invoke('commandStatus', {
        'command_id': result['command_id'] as String,
      });
      if (status['status'] == 'succeeded') return status;
      if (status['status'] == 'failed') {
        throw StateError(
          status['error_code'] as String? ?? 'SDK_OPERATION_FAILED',
        );
      }
      await Future<void>.delayed(const Duration(milliseconds: 250));
    }
    throw StateError('SDK_COMMAND_TIMEOUT');
  }
}

final class YuchengWatchGateway implements WatchGateway {
  String? _connectedDeviceId;
  @override
  Future<void> initialize() async {
    await BoardBridge.invoke('start');
    for (var i = 0; i < 60; i++) {
      try {
        final data = await BoardBridge.invoke('snapshot');
        final sdk = data['sdk'] as Map<String, dynamic>?;
        final state = sdk?['state'];
        if (state == 'connected' || state == 'disconnected') return;
        if (state == 'unavailable' || state == 'permission_required') {
          throw StateError('SDK_NOT_READY');
        }
      } on PlatformException catch (error) {
        if (error.code != 'SERVICE_STARTING') rethrow;
      }
      await Future<void>.delayed(const Duration(milliseconds: 250));
    }
    throw StateError('SERVICE_START_TIMEOUT');
  }

  @override
  Future<List<WatchDevice>> scan({int seconds = 6}) async {
    final command = await BoardBridge.command('scan');
    if (command['devices'] is List) {
      return (command['devices'] as List)
          .map((dynamic raw) {
            final item = raw as Map<String, dynamic>;
            return WatchDevice(
              id: item['device_id'] as String,
              name: item['name'] as String,
              rssi: item['rssi'] as int?,
            );
          })
          .toList(growable: false);
    }
    final data = await BoardBridge.invoke('snapshot');
    final scanned =
        ((data['sdk'] as Map<String, dynamic>?)?['last_scan_device_ids']
                    as List<dynamic>? ??
                [])
            .toSet();
    return (data['devices'] as List<dynamic>)
        .where(
          (dynamic raw) =>
              scanned.contains((raw as Map<String, dynamic>)['device_id']),
        )
        .map((dynamic raw) {
          final item = raw as Map<String, dynamic>;
          return WatchDevice(
            id: item['device_id'] as String,
            name: item['name'] as String,
          );
        })
        .toList(growable: false);
  }

  @override
  Future<bool> connect(String deviceId) async {
    await BoardBridge.command('connect', deviceId);
    final data = await BoardBridge.invoke('snapshot');
    final sdk = data['sdk'] as Map<String, dynamic>;
    final connected = sdk['connections'] is List
        ? (sdk['connections'] as List).any(
            (dynamic c) =>
                c['device_id'] == deviceId && c['state'] == 'connected',
          )
        : sdk['device_id'] == deviceId;
    if (connected) _connectedDeviceId = deviceId;
    return connected;
  }

  @override
  Future<List<PendingWatchRecord>> syncPendingHealthData({
    String? deviceId,
  }) async {
    var target = deviceId ?? _connectedDeviceId;
    await BoardBridge.command('sync', target);
    final data = await BoardBridge.invoke('snapshot');
    final pending = data['pending'] as List<dynamic>;
    if (target == null) {
      final sources = pending
          .map((dynamic p) => p['device_id'])
          .whereType<String>()
          .toSet();
      if (sources.length > 1) throw StateError('DEVICE_SELECTION_REQUIRED');
      if (sources.length == 1) target = sources.single;
    }
    return pending
        .where((dynamic p) => target == null || p['device_id'] == target)
        .map((dynamic raw) {
          final item = raw as Map<String, dynamic>;
          return PendingWatchRecord(
            kind: item['metric'] as String,
            capturedAtSeconds:
                DateTime.parse(
                  item['measured_at'] as String,
                ).millisecondsSinceEpoch ~/
                1000,
            values: item['value'] is num
                ? {item['metric'] as String: item['value'] as num}
                : {},
            units: {item['metric'] as String: item['unit'] as String},
            deviceId: item['device_id'] as String?,
            pendingId: item['pending_id'] as String?,
            sdkPayload: item['sdk_payload'] as Map<String, dynamic>?,
          );
        })
        .toList(growable: false);
  }

  @override
  Future<void> close() async {
    // Disposing a page must never stop the foreground service or disconnect BLE.
  }
}
