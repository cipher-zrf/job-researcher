/**
 * Google Apps Script Webhook for `job-researcher Tracker`
 *
 * Setup (2 minutes):
 * 1. Open your Google Sheet (`job-researcher Tracker`) -> Extensions -> Apps Script.
 * 2. Paste this entire file into Code.gs and Save.
 * 3. In Project Settings (gear icon) -> Script Properties, add:
 *      Property: WEBHOOK_SECRET
 *      Value:    <any random passphrase you invent, same value as GitHub Secret SHEETS_WEBHOOK_SECRET>
 * 4. Click Deploy -> New deployment -> Type: Web app:
 *      Execute as: Me
 *      Who has access: Anyone
 * 5. Copy the Web app URL and save it as GitHub Secret `SHEETS_WEBHOOK_URL`.
 */

const SHEET_NAME = "Jobs";
const LINK_COL_INDEX = 9; // 0-based index of column J ("Link")

function doPost(e) {
  try {
    const payload = JSON.parse(e.postData.contents || "{}");
    const expectedSecret = PropertiesService.getScriptProperties().getProperty("WEBHOOK_SECRET") || "";

    if (expectedSecret && payload.secret !== expectedSecret) {
      return _jsonResponse({ ok: false, error: "Unauthorized" });
    }

    const rows = Array.isArray(payload.rows) ? payload.rows : [];
    if (rows.length === 0) {
      return _jsonResponse({ ok: true, appended: 0, skipped_duplicates: 0 });
    }

    const ss = SpreadsheetApp.getActiveSpreadsheet();
    const sheet = ss.getSheetByName(SHEET_NAME) || ss.getSheets()[0];

    // Collect existing URLs from column J for sheet-side deduplication
    const lastRow = sheet.getLastRow();
    const existingUrls = new Set();
    if (lastRow > 1) {
      const linkValues = sheet.getRange(2, LINK_COL_INDEX + 1, lastRow - 1, 1).getValues();
      for (let i = 0; i < linkValues.length; i++) {
        const val = String(linkValues[i][0] || "").trim();
        if (val) existingUrls.add(val);
      }
    }

    const freshRows = [];
    let skipped = 0;
    for (let i = 0; i < rows.length; i++) {
      const row = rows[i];
      const url = String((row && row[LINK_COL_INDEX]) || "").trim();
      if (url && existingUrls.has(url)) {
        skipped++;
        continue;
      }
      if (url) existingUrls.add(url);
      freshRows.push(row);
    }

    if (freshRows.length > 0) {
      const startRow = sheet.getLastRow() + 1;
      sheet.getRange(startRow, 1, freshRows.length, freshRows[0].length).setValues(freshRows);
    }

    return _jsonResponse({
      ok: true,
      appended: freshRows.length,
      skipped_duplicates: skipped,
    });
  } catch (err) {
    return _jsonResponse({ ok: false, error: String(err) });
  }
}

function _jsonResponse(obj) {
  return ContentService.createTextOutput(JSON.stringify(obj)).setMimeType(
    ContentService.MimeType.JSON
  );
}
