import assert from 'node:assert/strict';
import test from 'node:test';
import {
  calculateCreditCost,
  getJimengModelOption,
  jimengModelOptions,
} from './creation.js';

test('Seedance 2.5 is selectable and costs 130 credits per five seconds', () => {
  const model = getJimengModelOption('seedance2.5');

  assert.equal(model.label, 'Seedance 2.5');
  assert.equal(model.pricePer5, 130);
  assert.equal(jimengModelOptions.filter((item) => item.value === 'seedance2.5').length, 1);
  assert.equal(calculateCreditCost('seedance2.5', [5]), 130);
  assert.equal(calculateCreditCost('seedance2.5', [10]), 260);
  assert.equal(calculateCreditCost('seedance2.5', [15]), 390);
});

test('all six models advertised by the active Dreamina account are selectable', () => {
  assert.deepEqual(
    jimengModelOptions.map((item) => item.value),
    [
      'seedance2.0fast',
      'seedance2.0',
      'seedance2.0_vip',
      'seedance2.0fast_vip',
      'seedance2.5',
      'seedance2.0mini',
    ],
  );
  assert.equal(getJimengModelOption('seedance2.0_vip').pricePer5, 70);
  assert.equal(getJimengModelOption('seedance2.0fast_vip').pricePer5, 45);
});
