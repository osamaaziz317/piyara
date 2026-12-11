// Independent reference for checking migrated books without opening the old app.
import fs from 'node:fs';
import {replay, allOutstanding, trialTotals, publicDocument} from './legacy-accounting.mjs';
import {buildReportData} from './legacy-reports.mjs';
const snapshot = JSON.parse(fs.readFileSync(0, 'utf8'));
const book = replay(snapshot.data);
process.stdout.write(JSON.stringify({
  groups: Object.fromEntries(trialTotals(book).rows.map(r => [r.id,r.group])),
  cash: buildReportData(book,snapshot.data,'cash-statement',{from:'1900-01-01',to:'9999-12-31'}).days.map(r => [r.date,r.opening,r.received,r.paid,r.closing]),
  balances: Object.fromEntries(trialTotals(book).rows.map(r => [r.id, r.debit-r.credit])),
  journal: [...book.ledgerEntries].flatMap(([account,rows]) => rows.map(r => [r.doc.date ? r.doc.id : '',account,r.debit/10000,r.credit/10000])),
  stock: [...book.stock.values()].map(r => [r.itemId, r.warehouseId, r.damaged, r.quantity / 10000, r.value / 10000]),
  outstanding: Object.fromEntries(allOutstanding(book).map(r => [r.id,r.outstanding])),
  totals: Object.fromEntries(book.posted.map(r => [r.id,publicDocument(r).total]))
}));
