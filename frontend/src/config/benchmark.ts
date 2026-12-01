/**
 * Static benchmark summary. Every value is copied from docs/MODEL_CARD.md
 * (test-dev single look, val ranking, ONNX latency table). Do not edit by hand;
 * regenerate from ml/reports/*.json when the model card changes.
 */
export const BENCHMARK = {
  source: 'docs/MODEL_CARD.md',
  model: 'thebenmerlin/Vigil',
  scope: 'aerial-only (VisDrone)',
  rows: [
    { label: 'test-dev mAP@0.5', value: '0.3719' },
    { label: 'test-dev mAP@0.5:0.95', value: '0.2178' },
    { label: 'val mAP@0.5', value: '0.4527' },
    { label: 'ONNX latency p50 (2 CPU threads)', value: '289.8 ms' }
  ]
} as const
