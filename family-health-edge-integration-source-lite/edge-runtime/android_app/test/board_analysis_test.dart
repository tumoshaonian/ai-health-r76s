import 'package:flutter_test/flutter_test.dart';
import 'package:family_health_edge_android/health_rules.dart';
import 'package:family_health_edge_android/board_analysis.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  test(
    'saved SDK records run through original rules with member and confirmation intact',
    () async {
      final original = await loadHealthRuleConfig();
      final config = HealthRuleConfig(
        ruleVersion: original.ruleVersion,
        approvalStatus: original.approvalStatus,
        metrics: {
          ...original.metrics,
          'heart_rate': const MetricRule(
            canonicalUnit: 'bpm',
            conversions: {},
            maxAgeDays: 30,
            minimumHistory: 3,
            relativeChangeThreshold: 0.2,
          ),
        },
      );
      final result = BoardAnalysis(HealthRuleEngine(config)).evaluate({
        'member_id': 'a',
        'now': '2026-10-31T08:00:00Z',
        'records': [
          {
            'record_id': 'new',
            'member_id': 'a',
            'metric': 'heart_rate',
            'value': 100,
            'unit': 'bpm',
            'measured_at': '2026-10-31T07:59:00Z',
            'confirmed': true,
          },
          for (var i = 0; i < 3; i++)
            {
              'record_id': 'old$i',
              'member_id': 'a',
              'metric': 'heart_rate',
              'value': 60,
              'unit': 'bpm',
              'measured_at': '2026-10-30T0${i + 1}:00:00Z',
              'confirmed': true,
            },
          {
            'record_id': 'steps',
            'member_id': 'a',
            'metric': 'steps',
            'value': 1000,
            'unit': 'count',
            'measured_at': '2026-10-31T07:59:00Z',
            'confirmed': true,
          },
        ],
      });
      expect(result['member_id'], 'a');
      expect(result['rule_version'], original.ruleVersion);
      expect(result['attention_level'], 'OBSERVE');
      expect(result['diagnosis'], isNull);
      expect(result['unsupported_metrics'], ['steps']);
      expect((result['measurements'] as List).single['value'], 100);
      expect(
        (result['measurements'] as List).single['warnings'],
        contains('REFERENCE_RANGE_MISSING'),
      );
      expect(result['product_release_allowed'], false);
    },
  );
  test(
    'analysis rejects unconfirmed and cross-member database input',
    () async {
      final analysis = BoardAnalysis(
        HealthRuleEngine(await loadHealthRuleConfig()),
      );
      Map<String, Object?> record(bool confirmed, String member) => {
        'member_id': member,
        'metric': 'heart_rate',
        'value': 72,
        'unit': 'bpm',
        'measured_at': '2026-10-31T07:59:00Z',
        'confirmed': confirmed,
      };
      expect(
        () => analysis.evaluate({
          'member_id': 'a',
          'now': '2026-10-31T08:00:00Z',
          'records': [record(false, 'a')],
        }),
        throwsA(isA<HealthRuleInputException>()),
      );
      expect(
        () => analysis.evaluate({
          'member_id': 'a',
          'now': '2026-10-31T08:00:00Z',
          'records': [record(true, 'b')],
        }),
        throwsA(isA<HealthRuleInputException>()),
      );
    },
  );
  test('simulated provenance remains visible in analysis output', () async {
    final analysis = BoardAnalysis(
      HealthRuleEngine(await loadHealthRuleConfig()),
    );
    final result = analysis.evaluate({
      'member_id': 'lab',
      'now': '2026-10-31T08:00:00Z',
      'records': [
        {
          'member_id': 'lab',
          'metric': 'heart_rate',
          'value': 72,
          'unit': 'bpm',
          'measured_at': '2026-10-31T07:59:00Z',
          'confirmed': true,
          'simulated': true,
        },
      ],
    });
    expect(result['simulated_input'], true);
  });
  test(
    'confirmed household bounds are evaluated by the original engine while raw SDK extensions remain unsupported',
    () async {
      final engine = HealthRuleEngine(await loadHealthRuleConfig());
      final result = BoardAnalysis(engine).evaluate({
        'member_id': 'a',
        'now': '2026-11-01T08:00:00Z',
        'thresholds': {
          'metrics': {
            'heart_rate': {'min': 50, 'max': 90, 'unit': 'bpm'},
          },
        },
        'records': [
          {
            'member_id': 'a',
            'metric': 'heart_rate',
            'value': 100,
            'unit': 'bpm',
            'measured_at': '2026-11-01T07:59:00Z',
            'confirmed': true,
          },
          {
            'member_id': 'a',
            'metric': 'sdk_record',
            'value': null,
            'unit': 'vendor_defined',
            'measured_at': '2026-11-01T07:59:00Z',
            'confirmed': true,
            'sdk_payload': {'unknown': 17},
          },
        ],
      });
      expect(result['attention_level'], 'ATTENTION');
      final reading = (result['measurements'] as List).single as Map;
      expect(reading['reference_high'], 90);
      expect(
        (reading['triggers'] as List).any(
          (t) => t['code'] == 'ABOVE_PROVIDED_REFERENCE',
        ),
        true,
      );
      expect(result['unsupported_metrics'], ['sdk_record']);
      expect(result['diagnosis'], isNull);
    },
  );
}
