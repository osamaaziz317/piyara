export const combinedTradeGroup = {
  id: 'trade-receivables-payables',
  name: 'Trade Receivables + Trade Payables',
  urdu: 'وصولیاں + ادائیگیاں',
};

export function isCombinedTradeGroupMember(group) {
  return group === 'Trade Receivables' || group === 'Trade Payables';
}
