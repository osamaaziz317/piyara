export const moduleSections = [
  {id: 'coding', title: 'Coding', symbol: 'folder-code', children: [
    ['parties', 'Party accounts'], ['items', 'Items'], ['cities', 'Cities'],
    ['categories', 'Item categories'], ['units', 'Units of measurement'], ['groups', 'Account groups'],
    ['warehouses', 'Warehouses'], ['cash', 'Cash accounts'], ['banks', 'Banks'],
    ['methods', 'Payment methods'], ['salesmen', 'Salesmen'],
  ]},
  {id: 'financial', title: 'Financial Transactions', symbol: 'wallet', children: [
    ['receipt', 'Cash receipt voucher'], ['payment', 'Cash payment voucher'], ['opening', 'Opening balances'],
    ['journal', 'Journal voucher'], ['transfer', 'Account transfer'],
  ]},
  {id: 'inventory', title: 'Inventory', symbol: 'package', children: [
    ['purchase', 'Purchase'], ['counter', 'Counter sale'], ['sale', 'Sale credit'],
    ['purchase-return', 'Purchase return'], ['sale-return', 'Sale return'],
    ['breakage-receive', 'Breakage receive'], ['breakage-dispatch', 'Breakage dispatch'],
  ]},
];
