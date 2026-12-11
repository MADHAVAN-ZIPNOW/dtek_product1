/**
 * WeCare4U | Recruitment & Candidate Tracking : receives one candidate per finished call from the Talkwise server.
 *
 * What it does (and nothing else):
 *  - finds the candidate already in the sheet (by mobile number; by exact name only when the call had no mobile and exactly one row has that name)
 *    and fills ONLY EMPTY cells of that row. A cell that already has a value is never changed.
 *  - otherwise adds the candidate in the first row below the last candidate (name or mobile), in the same banded colours as the rows above.
 *  - adds ONE column at the right the first time: Duty Hours (12 / 24), the job length the candidate asked for. Nothing else is added.
 *  - colours the Candidate Name cell green / yellow / red (and puts the reason in a cell note). Only on a new row, or on an existing row whose name cell has no colour yet.
 *    Yellow has black letters; green and red have white letters (as the sheet's own green rows).
 *  - S.No is filled only when empty. The Date is written only when it differs from the date above (the way the sheet is kept today).
 *  - the same call is never written twice.
 *
 * Set up: see docs/wecare4u_sheet_setup.md. The word between the quotes on the TOKEN line must be the same as WECARE_SHEET_TOKEN on the server.
 */
var TOKEN = 'PASTE_YOUR_TOKEN_HERE';
var SHEET_NAME = 'Sheet1';
var COLORS = { green: '#38761d', yellow: '#f1c232', red: '#cc0000' };
var TEXT_ON = { green: '#ffffff', yellow: '#000000', red: '#ffffff' };
var COLUMN_PATTERNS = {            // payload key -> a pattern for the header text in the header row
  name: /candidate name/i, age: /^age$/i, mobile: /mobile/i, qualification: /qualification/i, experience: /experience/i,
  salary: /expected salary/i, role: /preferred job role/i, location: /current location/i, district: /district/i, source: /^source$/i,
  work_pref: /work preference/i, notes: /remarks \/ notes/i, shift: /preferred shift/i, gender: /gender/i,
  duty: /duty hours/i
};
var NEW_COLUMNS = [                // the ONE column added at the right when missing: [payload key, header text, width]
  ['duty', 'Duty Hours (12 / 24)', 20]
];
var OLD_EVALUATION_HEADERS = /^(age category|job availability|job priority|salary evaluation|chennai location flexibility|working hours flexibility|food & accommodation requirement|joining availability|overall category|evaluation remarks)$/i;

/** Run once by hand (Run > removeEvaluationColumns) to delete the evaluation columns that version 1.0.50 added. It touches only columns with exactly those headers. */
function removeEvaluationColumns() {
  var sh = SpreadsheetApp.getActiveSpreadsheet().getSheetByName(SHEET_NAME) || SpreadsheetApp.getActiveSpreadsheet().getSheets()[0];
  var head = 0, top = sh.getRange(1, 1, 10, Math.max(1, sh.getLastColumn())).getValues();
  for (var r = 0; r < top.length && !head; r++) for (var k = 0; k < top[r].length; k++) if (/candidate name/i.test(String(top[r][k]))) { head = r + 1; break; }
  if (!head) return;
  for (var c = sh.getLastColumn(); c >= 1; c--) if (OLD_EVALUATION_HEADERS.test(String(top[head - 1][c - 1]).trim())) sh.deleteColumn(c);
}


function doGet() { return out_({ ok: true, detail: 'WeCare4U sheet script is running.' }); }

function doPost(e) {
  var lock = LockService.getScriptLock();
  try {
    lock.waitLock(25000);
    var body = JSON.parse(e.postData.contents);
    if (!TOKEN || TOKEN.indexOf('PASTE_') === 0 || body.token !== TOKEN) return out_({ ok: false, detail: 'Not allowed.' });
    return out_(write_(body));
  } catch (err) {
    return out_({ ok: false, detail: 'Error: ' + String(err).slice(0, 150) });
  } finally {
    try { lock.releaseLock(); } catch (x) {}
  }
}

function out_(obj) { return ContentService.createTextOutput(JSON.stringify(obj)).setMimeType(ContentService.MimeType.JSON); }
function digits_(v) { var d = String(v == null ? '' : v).replace(/\D/g, ''); return d.length >= 10 ? d.slice(-10) : ''; }
function norm_(v) { return String(v == null ? '' : v).toLowerCase().replace(/\s+/g, ' ').trim(); }
function blank_(v) { return String(v == null ? '' : v).trim() === ''; }

function write_(body) {
  var props = PropertiesService.getScriptProperties();
  var seen = JSON.parse(props.getProperty('SEEN') || '[]');
  if (body.callId && seen.indexOf(body.callId) >= 0) return { ok: true, detail: 'Already written.', row: 0 };

  var sh = SpreadsheetApp.getActiveSpreadsheet().getSheetByName(SHEET_NAME) || SpreadsheetApp.getActiveSpreadsheet().getSheets()[0];
  var c = body.candidate || {};
  if (blank_(c.name) && blank_(c.mobile)) return { ok: false, detail: 'No name or mobile number in this call.', row: 0 };

  // the header row and the column of each field, found by the header text (so a moved column still works)
  var width = Math.min(sh.getLastColumn(), 30), head = 0, cols = {};
  var top = sh.getRange(1, 1, 10, width).getValues();
  for (var r = 0; r < top.length && !head; r++) {
    for (var k = 0; k < top[r].length; k++) if (/candidate name/i.test(String(top[r][k]))) { head = r + 1; break; }
  }
  if (!head) return { ok: false, detail: 'Header row not found.', row: 0 };
  var headers = top[head - 1];
  Object.keys(COLUMN_PATTERNS).forEach(function (key) {
    for (var i = 0; i < headers.length; i++) if (COLUMN_PATTERNS[key].test(String(headers[i]).trim())) { cols[key] = i + 1; break; }
  });
  if (!cols.name || !cols.mobile) return { ok: false, detail: 'Name or Mobile column not found.', row: 0 };
  // the duty column: added to the right of the last header, once, in the same look as the header next to them
  var lastHead = 0;
  for (var h = 0; h < headers.length; h++) if (!blank_(headers[h])) lastHead = h + 1;
  NEW_COLUMNS.forEach(function (nc) {
    if (cols[nc[0]]) return;
    lastHead++;
    if (lastHead > sh.getMaxColumns()) sh.insertColumnsAfter(sh.getMaxColumns(), lastHead - sh.getMaxColumns());  // the sheet may have no spare column at the right (that was the 'coordinates outside the sheet' error)
    var hc = sh.getRange(head, lastHead);
    sh.getRange(head, lastHead - 1).copyTo(hc, SpreadsheetApp.CopyPasteType.PASTE_FORMAT, false);
    hc.setValue(nc[1]);
    sh.setColumnWidth(lastHead, nc[2] * 7);
    cols[nc[0]] = lastHead;
  });
  width = Math.max(width, lastHead);
  var last = sh.getLastRow();
  var count = Math.max(0, last - head);
  var nameVals = count ? sh.getRange(head + 1, cols.name, count, 1).getValues() : [];
  var mobVals = count ? sh.getRange(head + 1, cols.mobile, count, 1).getValues() : [];
  var noteVals = cols.notes && count ? sh.getRange(head + 1, cols.notes, count, 1).getValues() : [];

  // 1) the candidate that is already there
  var row = 0, m = digits_(c.mobile), nm = norm_(c.name);
  if (m) {
    for (var i = 0; i < count; i++) if (digits_(mobVals[i][0]) === m) { row = head + 1 + i; break; }
  } else if (nm) {
    var hits = [];
    for (var j = 0; j < count; j++) if (norm_(nameVals[j][0]) === nm) hits.push(head + 1 + j);
    if (hits.length === 1) row = hits[0];
  }
  var isNew = !row;

  // 2) or the first row below the last candidate
  if (isNew) {
    var lastUsed = head;
    for (var n = 0; n < count; n++) if (!blank_(nameVals[n][0]) || !blank_(mobVals[n][0]) || (noteVals.length && !blank_(noteVals[n][0]))) lastUsed = head + 1 + n;
    row = lastUsed + 1;
    if (row > sh.getMaxRows()) sh.insertRowsAfter(sh.getMaxRows(), row - sh.getMaxRows());  // and no spare row at the bottom
    if (row > head + 2) sh.getRange(row - 2, 1, 1, width).copyTo(sh.getRange(row, 1, 1, width), SpreadsheetApp.CopyPasteType.PASTE_FORMAT, false);  // same banding as two rows above
  }

  // 3) fill only the empty cells
  var changed = 0;
  Object.keys(cols).forEach(function (key) {
    var v = c[key];
    if (blank_(v)) return;
    var cell = sh.getRange(row, cols[key]);
    var cur = String(cell.getValue()).trim();
    if (cur !== '') return;                              // never change what is already there
    cell.setValue(key === 'mobile' ? Number(digits_(v) || v) : v);
    changed++;
  });
  if (isNew) {
    var sno = sh.getRange(row, 1);
    if (blank_(sno.getValue())) {
      var colA = sh.getRange(head + 1, 1, Math.max(1, row - head), 1).getValues(), top_ = 0;
      colA.forEach(function (x) { var q = Number(x[0]); if (!isNaN(q) && q > top_) top_ = q; });
      sno.setValue(top_ + 1);
    }
    var dateCell = sh.getRange(row, 2);
    if (body.date && blank_(dateCell.getValue())) {
      var above = '';
      for (var p = row - 1; p > head && !above; p--) { var dv = sh.getRange(p, 2).getDisplayValue(); if (!blank_(dv)) above = dv; }
      if (norm_(above) !== norm_(body.date)) dateCell.setNumberFormat('@').setValue(body.date);
    }
  }

  // 4) the colour of the Candidate Name cell
  var rating = body.rating || {}, nameCell = sh.getRange(row, cols.name);
  var baseBg = sh.getRange(row, 1).getBackground();
  if (isNew) { nameCell.setBackground(baseBg).setFontColor(sh.getRange(row, 2).getFontColor()); nameCell.clearNote(); }
  var uncoloured = nameCell.getBackground() === baseBg;
  if (COLORS[rating.color] && uncoloured) {
    nameCell.setBackground(COLORS[rating.color]).setFontColor(TEXT_ON[rating.color]);
    nameCell.setNote(rating.color.toUpperCase() + ': ' + (rating.reasons || []).join('; '));
  }

  if (body.callId) { seen.push(body.callId); props.setProperty('SEEN', JSON.stringify(seen.slice(-300))); }
  return { ok: true, detail: (isNew ? 'Added row ' : 'Updated row ') + row + ' (' + changed + ' cells filled).', row: row };
}
