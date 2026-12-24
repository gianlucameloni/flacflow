/** Upper tail of Binomial(n, 1/2), for a fixed session of at most 20 trials. */
export function chancePercent(correct: number, total: number) {
  let combinations = 1;
  let favorable = 1;
  for (let i = 1; i <= total - correct; i++) {
    combinations = (combinations * (total - i + 1)) / i;
    favorable += combinations;
  }
  return (100 * favorable) / 2 ** total;
}
