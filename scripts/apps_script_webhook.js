/**
 * Google Apps Script Webhook for `job-researcher Tracker`
 *
 * Setup (2 minutes):
 * 1. Open your Google Sheet (`job-researcher Tracker`) -> Extensions -> Apps Script
 *    (or create a standalone project at https://script.google.com if multi-account login blocks Extensions).
 * 2. Paste this entire file into Code.gs and Save.
 * 3. In Project Settings (gear icon) -> Script Properties, add:
 *      Property: WEBHOOK_SECRET
 *      Value:    <any random passphrase you invent, same value as GitHub Secret SHEETS_WEBHOOK_SECRET>
 *    If using a standalone Apps Script project (not opened from inside the Sheet), also add:
 *      Property: SPREADSHEET_ID
 *      Value:    <the ID from https://docs.google.com/spreadsheets/d/<SPREADSHEET_ID>/edit>
 * 4. Click Deploy -> New deployment -> Type: Web app:
 *      Execute as: Me
 *      Who has access: Anyone
 *    (When updating existing code later: Deploy -> Manage deployments -> Edit -> New version -> Deploy.)
 * 5. Copy the Web app URL and save it as GitHub Secret `SHEETS_WEBHOOK_URL`.
 */

const SHEET_NAME = "Jobs";
const DATE_FOUND_COL_INDEX = 0; // A ("Date Found")
const COMPANY_COL_INDEX = 3;    // D ("Company")
const PUBLISHED_COL_INDEX = 6;  // G ("Published")
const LINK_COL_INDEX = 9;       // J ("Link")
const STATUS_COL_INDEX = 10;    // K ("Status")
const MS_PER_DAY = 86400000;

function doPost(e) {
  try {
    const payload = JSON.parse((e && e.postData && e.postData.contents) || "{}");
    const props = PropertiesService.getScriptProperties();
    const expectedSecret = (props.getProperty("WEBHOOK_SECRET") || "").trim();
    const providedSecret = String(payload.secret || "").trim();

    if (expectedSecret && providedSecret !== expectedSecret) {
      return _jsonResponse({ ok: false, error: "Unauthorized" });
    }

    const rows = Array.isArray(payload.rows) ? payload.rows : [];
    const activeUrls = Array.isArray(payload.active_urls) ? payload.active_urls : [];
    const healthyBoards = Array.isArray(payload.healthy_ats_boards)
      ? payload.healthy_ats_boards
      : [];
    const expireAfterDays = Number(payload.expire_new_after_days) || 21;

    if (rows.length === 0 && activeUrls.length === 0) {
      return _jsonResponse({
        ok: true,
        appended: 0,
        skipped_duplicates: 0,
        marked_closed: 0,
        marked_expired: 0,
      });
    }

    const spreadsheetId = (props.getProperty("SPREADSHEET_ID") || "").trim();
    const ss = spreadsheetId
      ? SpreadsheetApp.openById(spreadsheetId)
      : SpreadsheetApp.getActiveSpreadsheet();
    if (!ss) {
      return _jsonResponse({
        ok: false,
        error: "No active spreadsheet. Set Script Property SPREADSHEET_ID for standalone Apps Script.",
      });
    }
    const sheet = ss.getSheetByName(SHEET_NAME) || ss.getSheets()[0];

    const lastRow = sheet.getLastRow();
    const existingUrls = new Set();
    let markedClosed = 0;
    let markedExpired = 0;

    if (lastRow > 1) {
      const existingData = sheet.getRange(2, 1, lastRow - 1, STATUS_COL_INDEX + 1).getValues();
      const hasSync = activeUrls.length > 0;
      const activeUrlSet = new Set();
      const healthyBoardSet = new Set();
      if (hasSync) {
        for (let i = 0; i < activeUrls.length; i++) {
          const u = String(activeUrls[i] || "").trim();
          if (u) activeUrlSet.add(u);
        }
        for (let i = 0; i < healthyBoards.length; i++) {
          const b = String(healthyBoards[i] || "").trim().toLowerCase();
          if (b) healthyBoardSet.add(b);
        }
      }

      const nowMs = Date.now();
      for (let i = 0; i < existingData.length; i++) {
        const row = existingData[i];
        const url = String(row[LINK_COL_INDEX] || "").trim();
        if (url) existingUrls.add(url);

        if (!hasSync || !url || activeUrlSet.has(url)) {
          continue;
        }

        // Only update untouched rows in "New" status; never touch Saved/Applied/Interview/etc.
        const status = String(row[STATUS_COL_INDEX] || "").trim().toLowerCase();
        if (status !== "new") {
          continue;
        }

        const company = String(row[COMPANY_COL_INDEX] || "").trim().toLowerCase();
        const sheetRowNum = i + 2;
        if (healthyBoardSet.has(company)) {
          sheet.getRange(sheetRowNum, STATUS_COL_INDEX + 1).setValue("Closed");
          markedClosed++;
        } else {
          const refDate = _parseSheetDate(row[PUBLISHED_COL_INDEX]) || _parseSheetDate(row[DATE_FOUND_COL_INDEX]);
          if (refDate && (nowMs - refDate.getTime()) / MS_PER_DAY > expireAfterDays) {
            sheet.getRange(sheetRowNum, STATUS_COL_INDEX + 1).setValue("Expired");
            markedExpired++;
          }
        }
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
      marked_closed: markedClosed,
      marked_expired: markedExpired,
    });
  } catch (err) {
    return _jsonResponse({ ok: false, error: String(err) });
  }
}

function _parseSheetDate(val) {
  if (!val) return null;
  if (val instanceof Date && !isNaN(val.getTime())) {
    return val;
  }
  const str = String(val).trim();
  if (!str || str.toLowerCase() === "unknown") return null;
  const parsed = new Date(str);
  return isNaN(parsed.getTime()) ? null : parsed;
}

function _jsonResponse(obj) {
  return ContentService.createTextOutput(JSON.stringify(obj)).setMimeType(
    ContentService.MimeType.JSON
  );
}
