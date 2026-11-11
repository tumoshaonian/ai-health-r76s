import 'dart:convert';
import 'package:flutter/services.dart';
import 'health_rules.dart';

/// Adapts persisted member records to the existing engine; rules live only in health_rules.dart.
final class BoardAnalysis {
  const BoardAnalysis(this.engine);
  final HealthRuleEngine engine;

  Map<String, Object?> evaluate(Map<String, dynamic> input) {
    final member = input['member_id'] as String;
    final now = DateTime.parse(input['now'] as String).toUtc();
    final byMetric = <String, List<Map<String, dynamic>>>{};
    final unsupported = <String>{};
    for (final raw in input['records'] as List<dynamic>) {
      final record = Map<String, dynamic>.from(raw as Map);
      if (record['member_id'] != member || record['confirmed'] != true) {
        throw const HealthRuleInputException(
          'TASK_NOT_CONFIRMED',
          '成员不匹配或数据未经确认',
        );
      }
      final metric = record['metric'] as String;
      if (!engine.config.metrics.containsKey(metric)) {
        unsupported.add(metric);
        continue;
      }
      byMetric.putIfAbsent(metric, () => []).add(record);
    }
    final measurements = <HealthMeasurement>[];
    for (final group in byMetric.entries) {
      final records = group.value
        ..sort(
          (a, b) => DateTime.parse(
            a['measured_at'] as String,
          ).compareTo(DateTime.parse(b['measured_at'] as String)),
        );
      final latest = records.last;
      final thresholds =
          (input['thresholds'] as Map<String, dynamic>?)?['metrics']
              as Map<String, dynamic>?;
      final bounds = thresholds?[group.key] as Map<String, dynamic>?;
      measurements.add(
        HealthMeasurement(
          metric: group.key,
          value: (latest['value'] as num).toDouble(),
          unit: latest['unit'] as String,
          measuredAt: DateTime.parse(latest['measured_at'] as String),
          confirmed: true,
          referenceLow: ((latest['reference_low'] ?? bounds?['min']) as num?)
              ?.toDouble(),
          referenceHigh: ((latest['reference_high'] ?? bounds?['max']) as num?)
              ?.toDouble(),
          referenceSource:
              latest['reference_source'] as String? ??
              (bounds == null ? null : 'family_confirmed_configuration'),
          history: records
              .take(records.length - 1)
              .toList()
              .reversed
              .take(maxHistoryPerMeasurement)
              .toList()
              .reversed
              .map(
                (r) => HealthHistoryPoint(
                  value: (r['value'] as num).toDouble(),
                  unit: r['unit'] as String,
                  confirmed: true,
                ),
              )
              .toList(),
        ),
      );
    }
    final result = measurements.isEmpty
        ? <String, Object?>{
            'analysis_status': 'no_supported_measurements',
            'rule_version': engine.config.ruleVersion,
            'approval_status': engine.config.approvalStatus,
            'product_release_allowed': false,
            'diagnosis': null,
            'disease_probability': null,
            'measurements': <Object>[],
            'disclaimer': healthDisclaimer,
          }
        : engine.evaluate(
            measurements: measurements,
            confirmed: true,
            now: now,
          );
    return {
      ...result,
      'simulated_input': (input['records'] as List<dynamic>).any(
        (r) => (r as Map)['simulated'] == true,
      ),
      'member_id': member,
      'generated_at': now.toIso8601String(),
      'analysis_status': result['analysis_status'] ?? 'evaluated',
      'unsupported_metrics': unsupported.toList()..sort(),
    };
  }
}

/// Service-owned Dart isolate, independent of opening/closing the Flutter screen.
Future<void> startBoardAnalysisWorker() async {
  const channel = MethodChannel('com.familyhealth.edge/analysis');
  try {
    final analysis = BoardAnalysis(
      HealthRuleEngine(await loadHealthRuleConfig()),
    );
    channel.setMethodCallHandler((call) async {
      if (call.method != 'evaluate') throw MissingPluginException();
      try {
        final input =
            jsonDecode(call.arguments as String) as Map<String, dynamic>;
        return jsonEncode(analysis.evaluate(input));
      } on HealthRuleInputException catch (error) {
        throw PlatformException(code: error.code, message: '分析输入未通过校验');
      } catch (_) {
        throw PlatformException(
          code: 'ANALYSIS_INPUT_INVALID',
          message: '无法分析此输入',
        );
      }
    });
    await channel.invokeMethod<void>('ready');
  } catch (_) {
    await channel.invokeMethod<void>('failed');
  }
}
