/**
 * Outil de Collecte Mobile FEV - CNIVE 2026
 * Version amelioree :
 * - Enrolement AVEC ou SANS extrait de naissance (Colonne R)
 * - Mise a niveau NON-DESTRUCTIVE (preserves les 650+ eleves existants)
 * - Passage de classe 2025 -> 2026 pour Salif Ndongo B & Diacksao Fass 2
 * - Partage direct WhatsApp de l'application mobile de collecte
 * - Formules etendues jusqu'a 1500+ lignes sans erreur #ERROR!
 */

var SCHOOLS_CONFIG = [
  { name: "Écoles Sam Sam", code: "SAMSAM" },
  { name: "ECOPN : école Diacksao Fass 2", code: "ECOPN" },
  { name: "EDEN : Salif Ndongo B", code: "EDEN_SNB" }
];

var HEADERS_CNIVE = [
  "Identifiant CNIVE", "Nom", "Prénom", "Sexe (F/M)", "Date de Naissance",
  "Classe / Niveau", "Téléphone Tuteur", "V. Économique", "V. Scolaire",
  "V. Sanitaire", "V. Familiale", "V. Protection", "V. Environnementale",
  "Score Global", "Moyenne FEV", "Classification", "Photo (Lien Drive)",
  "Statut État Civil"
];

var GRADES_LIST = ['CI', 'CP', 'CE1', 'CE2', 'CM1', 'CM1 A', 'CM1 B', 'CM2', 'CM2 A', 'CM2 B'];
var BIRTH_CERT_STATUSES = ['Avec extrait de naissance', 'Sans extrait de naissance'];

function onOpen() {
  var ui = SpreadsheetApp.getUi();
  ui.createMenu('❄️ CNIVE')
    .addItem('✨ Mettre à niveau sans effacer (Colonne Extrait + Formules)', 'upgradeCniveToolPreserveData')
    .addItem('🎓 Passage de classe 2025 -> 2026 (Salif Ndongo B & Diacksao Fass 2)', 'promoteClasses2025to2026')
    .addItem('📱 Lien mobile & Partage WhatsApp', 'showWebAppLink')
    .addSeparator()
    .addItem('⚙️ Réinitialiser un classeur vierge (Attention : efface tout)', 'setupCniveTool')
    .addToUi();
}

function showWebAppLink() {
  var url = ScriptApp.getService().getUrl();
  if (!url) {
    SpreadsheetApp.getUi().alert("Veuillez déployer le script en tant qu'Application Web pour obtenir le lien mobile.");
    return;
  }
  var waPlain = "Collecte FEV CNIVE 2026 : ouvrez ce lien sur votre téléphone pour enrôler les élèves (avec ou sans extrait de naissance) et prendre la photo :\n" + url;
  var waMsg = encodeURIComponent(waPlain);
  var waUrl = "https://api.whatsapp.com/send?text=" + waMsg;

  var html = HtmlService.createHtmlOutput(
    '<div style="font-family:sans-serif;padding:6px;box-sizing:border-box;">' +
    '<p style="margin:0 0 10px 0;font-size:13px;color:#1e293b;">Ouvrez ce lien sur smartphone ou partagez-le sur WhatsApp aux enquêteurs / directeurs :</p>' +
    '<div style="display:flex;flex-wrap:wrap;gap:8px;margin-bottom:12px;">' +
    '  <a href="' + url + '" target="_blank" rel="noopener noreferrer" style="padding:9px 12px;border-radius:8px;background:#4f46e5;color:#fff;text-decoration:none;font-weight:bold;font-size:13px;">Ouvrir l\'application</a>' +
    '  <a href="' + waUrl + '" target="_blank" rel="noopener noreferrer" style="padding:9px 12px;border-radius:8px;background:#16a34a;color:#fff;text-decoration:none;font-weight:bold;font-size:13px;">📲 Envoyer sur WhatsApp</a>' +
    '  <button type="button" onclick="copyText(\'urlBox\')" style="padding:9px 12px;border-radius:8px;background:#0f172a;color:#fff;border:none;font-weight:bold;font-size:13px;cursor:pointer;">📋 Copier le lien</button>' +
    '  <button type="button" onclick="copyText(\'waBox\')" style="padding:9px 12px;border-radius:8px;background:#059669;color:#fff;border:none;font-weight:bold;font-size:13px;cursor:pointer;">📋 Copier message WhatsApp</button>' +
    '</div>' +
    '<input id="urlBox" type="text" style="width:100%;box-sizing:border-box;padding:9px;border:1px solid #cbd5e1;border-radius:8px;font-size:12px;" readonly value="' + url + '" onclick="this.select();"/>' +
    '<textarea id="waBox" style="position:absolute;left:-9999px;top:-9999px;" readonly>' + waPlain.replace(/</g, '&lt;') + '</textarea>' +
    '<p id="copyMsg" style="margin:8px 0 0 0;font-size:12px;font-weight:bold;color:#16a34a;min-height:16px;"></p>' +
    '<p style="margin:6px 0 0 0;font-size:11px;color:#64748b;">Astuce : si un message Google Drive apparaît sur PC multi-comptes, déployez avec Accès = « Tout le monde » et testez sur téléphone ou navigation privée.</p>' +
    '<script>function copyText(id){var el=document.getElementById(id);el.select();el.setSelectionRange(0,99999);try{navigator.clipboard.writeText(el.value);}catch(e){document.execCommand("copy");}document.getElementById("copyMsg").innerText="✓ Copié dans le presse-papiers !";}</script>' +
    '</div>'
  ).setWidth(520).setHeight(270);
  SpreadsheetApp.getUi().showModalDialog(html, "📱 Lien de saisie Mobile & WhatsApp");
}

function getFormulaSeparator() {
  try {
    var locale = SpreadsheetApp.getActiveSpreadsheet().getSpreadsheetLocale();
    var semicolonLocales = ["fr", "es", "de", "it", "ru", "pt", "nl", "sv", "no", "da"];
    var lang = locale.substring(0, 2).toLowerCase();
    return (semicolonLocales.indexOf(lang) > -1) ? ";" : ",";
  } catch (e) {
    return ";";
  }
}

function applySheetFormattingAndRules_(sheet, sep, maxRows, preserveExistingData) {
  var startRow = 3;
  var numRows = maxRows - startRow + 1;
  var numCols = HEADERS_CNIVE.length; // 18 (A..R)

  // Titre fusionne A1:R1
  try {
    sheet.getRange("A1:Z1").breakApart();
  } catch (e) {}
  sheet.getRange(1, 1, 1, numCols).merge();
  sheet.getRange(1, 1).setBackground("#1E293B").setFontColor("#FFFFFF").setFontWeight("bold").setFontSize(14)
    .setHorizontalAlignment("center").setVerticalAlignment("middle");
  sheet.setRowHeight(1, 45);

  // En-tetes ligne 2 (A2:R2)
  sheet.getRange(2, 1, 1, numCols).setValues([HEADERS_CNIVE])
    .setBackground("#334155").setFontColor("#FFFFFF").setFontWeight("bold")
    .setFontSize(10).setHorizontalAlignment("center").setVerticalAlignment("middle");
  sheet.setRowHeight(2, 35);

  // S'assurer que la feuille a assez de lignes
  if (sheet.getMaxRows() < maxRows) {
    sheet.insertRowsAfter(sheet.getMaxRows(), maxRows - sheet.getMaxRows());
  }

  // Formules N, O, P
  if (!preserveExistingData) {
    var formulas = [];
    for (var i = startRow; i <= maxRows; i++) {
      formulas.push([
        "=SUM(H" + i + ":M" + i + ")",
        "=ROUND(N" + i + "/6" + sep + " 1)",
        '=IF(SUM(H' + i + ':M' + i + ')=0' + sep + ' ""' + sep + ' IF(N' + i + '<=45' + sep + ' "Très faible / faible"' + sep + ' IF(N' + i + '<=75' + sep + ' "Modérée"' + sep + ' IF(N' + i + '<=105' + sep + ' "Élevée"' + sep + ' "Critique"))))'
      ]);
    }
    sheet.getRange(startRow, 14, numRows, 3).setFormulas(formulas);
  } else {
    // Completer uniquement les formules manquantes en N:P sans toucher aux lignes deja calculees
    var existingFormulas = sheet.getRange(startRow, 14, numRows, 3).getFormulas();
    var existingVals = sheet.getRange(startRow, 14, numRows, 3).getValues();
    var outFormulas = [];
    for (var r = 0; r < numRows; r++) {
      var rowNum = startRow + r;
      var fN = existingFormulas[r][0];
      var fO = existingFormulas[r][1];
      var fP = existingFormulas[r][2];
      var hasVal = existingVals[r][0] !== "" && existingFormulas[r][0] === "";
      outFormulas.push([
        fN || (hasVal ? "" : "=SUM(H" + rowNum + ":M" + rowNum + ")"),
        fO || (hasVal ? "" : "=ROUND(N" + rowNum + "/6" + sep + " 1)"),
        fP || (hasVal ? "" : '=IF(SUM(H' + rowNum + ':M' + rowNum + ')=0' + sep + ' ""' + sep + ' IF(N' + rowNum + '<=45' + sep + ' "Très faible / faible"' + sep + ' IF(N' + rowNum + '<=75' + sep + ' "Modérée"' + sep + ' IF(N' + rowNum + '<=105' + sep + ' "Élevée"' + sep + ' "Critique"))))')
      ]);
    }
    // Remplir les formules pour les lignes ou il n'y a ni formule ni valeur
    for (var r2 = 0; r2 < numRows; r2++) {
      var rowNum2 = startRow + r2;
      if (!existingFormulas[r2][0] && existingVals[r2][0] === "") {
        outFormulas[r2][0] = "=SUM(H" + rowNum2 + ":M" + rowNum2 + ")";
      }
      if (!existingFormulas[r2][1] && existingVals[r2][1] === "") {
        outFormulas[r2][1] = "=ROUND(N" + rowNum2 + "/6" + sep + " 1)";
      }
      if (!existingFormulas[r2][2] && existingVals[r2][2] === "") {
        outFormulas[r2][2] = '=IF(SUM(H' + rowNum2 + ':M' + rowNum2 + ')=0' + sep + ' ""' + sep + ' IF(N' + rowNum2 + '<=45' + sep + ' "Très faible / faible"' + sep + ' IF(N' + rowNum2 + '<=75' + sep + ' "Modérée"' + sep + ' IF(N' + rowNum2 + '<=105' + sep + ' "Élevée"' + sep + ' "Critique"))))';
      }
    }
    sheet.getRange(startRow, 14, numRows, 3).setFormulas(outFormulas);
  }

  // Validations de donnees (listes deroulantes)
  sheet.getRange(startRow, 4, numRows, 1).setDataValidation(
    SpreadsheetApp.newDataValidation().requireValueInList(['F', 'M'], true).setAllowInvalid(true).build()
  );
  sheet.getRange(startRow, 6, numRows, 1).setDataValidation(
    SpreadsheetApp.newDataValidation().requireValueInList(GRADES_LIST, true).setAllowInvalid(true).build()
  );

  var scoresList = [];
  for (var sc = 1; sc <= 20; sc++) {
    scoresList.push(String(sc));
  }
  sheet.getRange(startRow, 8, numRows, 6).setDataValidation(
    SpreadsheetApp.newDataValidation().requireValueInList(scoresList, true).setAllowInvalid(true).build()
  );

  // Colonne R (18) : Liste deroulante Avec / Sans extrait de naissance
  sheet.getRange(startRow, 18, numRows, 1).setDataValidation(
    SpreadsheetApp.newDataValidation().requireValueInList(BIRTH_CERT_STATUSES, true).setAllowInvalid(false).build()
  );

  // Bordures & alignement
  sheet.getRange(startRow, 1, numRows, numCols)
    .setFontSize(10).setVerticalAlignment("middle").setHorizontalAlignment("center")
    .setBorder(true, true, true, true, true, true, "#E2E8F0", SpreadsheetApp.BorderStyle.SOLID);

  // Mise en forme conditionnelle (Classification + Statut Etat Civil)
  var classificationRange = sheet.getRange(startRow, 16, numRows, 1);
  var certRange = sheet.getRange(startRow, 18, numRows, 1);
  var rules = [
    SpreadsheetApp.newConditionalFormatRule().whenTextEqualTo("Très faible / faible").setBackground("#E0F2FE").setFontColor("#0369A1").setBold(true).setRanges([classificationRange]).build(),
    SpreadsheetApp.newConditionalFormatRule().whenTextEqualTo("Modérée").setBackground("#D1FAE5").setFontColor("#047857").setBold(true).setRanges([classificationRange]).build(),
    SpreadsheetApp.newConditionalFormatRule().whenTextEqualTo("Élevée").setBackground("#FFEDD5").setFontColor("#C2410C").setBold(true).setRanges([classificationRange]).build(),
    SpreadsheetApp.newConditionalFormatRule().whenTextEqualTo("Critique").setBackground("#FFE4E6").setFontColor("#B91C1C").setBold(true).setRanges([classificationRange]).build(),
    SpreadsheetApp.newConditionalFormatRule().whenTextEqualTo("Sans extrait de naissance").setBackground("#FEE2E2").setFontColor("#B91C1C").setBold(true).setRanges([certRange]).build(),
    SpreadsheetApp.newConditionalFormatRule().whenTextEqualTo("Avec extrait de naissance").setBackground("#DCFCE7").setFontColor("#166534").setBold(true).setRanges([certRange]).build()
  ];
  sheet.setConditionalFormatRules(rules);

  for (var col = 1; col <= numCols; col++) {
    sheet.setColumnWidth(col, col === 18 ? 195 : 130);
  }
}

/**
 * Mise a niveau 100% NON-DESTRUCTIVE :
 * Ajoute la colonne R "Statut Etat Civil" (Avec / Sans extrait), etend formules & listes deroulantes a 1500+ lignes
 * SANS EFFACER aucune donnee existante.
 */
function upgradeCniveToolPreserveData() {
  var ss = SpreadsheetApp.getActiveSpreadsheet();
  var sep = getFormulaSeparator();
  var updatedCount = 0;

  SCHOOLS_CONFIG.forEach(function (school) {
    var sheet = ss.getSheetByName(school.name);
    if (!sheet) {
      sheet = ss.insertSheet(school.name);
      sheet.getRange("A1").setValue("Collecte FEV - " + school.name + " (" + school.code + ")");
      applySheetFormattingAndRules_(sheet, sep, 1500, false);
      updatedCount++;
      return;
    }

    var lastDataRow = Math.max(sheet.getLastRow(), 3);
    var maxRows = Math.max(1500, lastDataRow + 500);

    // Pre-remplir la colonne R sur les lignes existantes ou R est vide
    if (lastDataRow >= 3) {
      var namesVals = sheet.getRange(3, 2, lastDataRow - 2, 1).getValues();
      var dobVals = sheet.getRange(3, 5, lastDataRow - 2, 1).getValues();
      var certVals = sheet.getRange(3, 18, lastDataRow - 2, 1).getValues();
      var newCertVals = [];
      for (var i = 0; i < namesVals.length; i++) {
        var hasPupil = String(namesVals[i][0] || "").trim() !== "";
        var curCert = String(certVals[i][0] || "").trim();
        if (hasPupil && curCert === "") {
          var hasDob = String(dobVals[i][0] || "").trim() !== "" && String(dobVals[i][0]).toLowerCase() !== "sans extrait";
          newCertVals.push([hasDob ? "Avec extrait de naissance" : "Sans extrait de naissance"]);
        } else {
          newCertVals.push([certVals[i][0]]);
        }
      }
      sheet.getRange(3, 18, newCertVals.length, 1).setValues(newCertVals);
    }

    if (String(sheet.getRange("A1").getValue() || "").trim() === "") {
      sheet.getRange("A1").setValue("Collecte FEV - " + school.name + " (" + school.code + ")");
    }
    applySheetFormattingAndRules_(sheet, sep, maxRows, true);
    updatedCount++;
  });

  getOrCreatePhotosFolder();
  SpreadsheetApp.getUi().alert(
    "✨ Mise à niveau terminée (" + updatedCount + " feuilles) !\n" +
    "- Toutes vos données existantes ont été conservées.\n" +
    "- Colonne R 'Statut État Civil' (Avec / Sans extrait de naissance) ajoutée.\n" +
    "- Formules & validations étendues jusqu'à 1 500+ lignes."
  );
}

/**
 * Passage de classe 2025 -> 2026 pour Salif Ndongo B et Diacksao Fass 2 uniquement.
 * Securite anti-double-promotion : ignore toute feuille contenant deja des CM2.
 */
function promoteClasses2025to2026() {
  var ui = SpreadsheetApp.getUi();
  var confirm = ui.alert(
    "🎓 Passage de classe 2025 -> 2026",
    "Cette action fait passer les élèves inscrits en 2025 dans la classe supérieure (CI->CP, CP->CE1, CE1->CE2, CE2->CM1, CM1->CM2) pour :\n" +
    "- EDEN : Salif Ndongo B\n" +
    "- ECOPN : école Diacksao Fass 2\n\n" +
    "(Écoles Sam Sam n'est pas modifiée car déjà à jour 2026.)\n\nContinuer ?",
    ui.ButtonSet.YES_NO
  );
  if (confirm !== ui.Button.YES) return;

  var ss = SpreadsheetApp.getActiveSpreadsheet();
  var targets = ["ECOPN : école Diacksao Fass 2", "EDEN : Salif Ndongo B"];
  var map = { "CM1": "CM2", "CE2": "CM1", "CE1": "CE2", "CP": "CE1", "CI": "CP" };
  var report = [];

  targets.forEach(function (name) {
    var sheet = ss.getSheetByName(name);
    if (!sheet) {
      report.push(name + " : feuille introuvable");
      return;
    }
    var lastRow = sheet.getLastRow();
    if (lastRow < 3) {
      report.push(name + " : aucun élève");
      return;
    }
    var range = sheet.getRange(3, 6, lastRow - 2, 1); // Colonne F (Classe / Niveau)
    var vals = range.getValues();
    var hasCm2 = vals.some(function (r) {
      return String(r[0] || "").trim().toUpperCase().indexOf("CM2") === 0;
    });
    if (hasCm2) {
      report.push(name + " : IGNORÉE (contient déjà des élèves en CM2)");
      return;
    }

    var count = 0;
    var updated = vals.map(function (r) {
      var cur = String(r[0] || "").trim().toUpperCase();
      if (map[cur]) {
        count++;
        return [map[cur]];
      }
      return r;
    });
    range.setValues(updated);
    report.push(name + " : " + count + " élèves promus vers 2026");
  });

  ui.alert("🎓 Résultat du passage de classe :\n\n" + report.join("\n"));
}

/**
 * Reinitialise un classeur vierge (protege par confirmation).
 */
function setupCniveTool() {
  var ui = SpreadsheetApp.getUi();
  var confirm = ui.alert(
    "⚠️ ATTENTION : Effacement complet",
    "Cette action EFFACE toutes les lignes saisies dans les 3 onglets.\n" +
    "Si vous voulez conserver vos élèves actuels, cliquez sur NON et utilisez '✨ Mettre à niveau sans effacer'.\n\nVoulez-vous vraiment tout effacer et réinitialiser ?",
    ui.ButtonSet.YES_NO
  );
  if (confirm !== ui.Button.YES) return;

  var ss = SpreadsheetApp.getActiveSpreadsheet();
  var defaultSheet = ss.getSheetByName('Feuille 1') || ss.getSheetByName('Sheet 1');
  var sep = getFormulaSeparator();

  SCHOOLS_CONFIG.forEach(function (school) {
    var sheet = ss.getSheetByName(school.name);
    if (!sheet) {
      sheet = ss.insertSheet(school.name);
    } else {
      sheet.clear();
    }
    sheet.getRange("A1").setValue("Collecte FEV - " + school.name + " (" + school.code + ")");
    applySheetFormattingAndRules_(sheet, sep, 1500, false);
  });

  if (defaultSheet && ss.getSheets().length > 3) {
    try { ss.deleteSheet(defaultSheet); } catch (e) {}
  }

  getOrCreatePhotosFolder();
  ui.alert("⚙️ CNIVE : Classeur vierge initialisé !\nSéparateur détecté : [ " + sep + " ].");
}

function getOrCreatePhotosFolder() {
  var folderName = "CNIVE_Photos_Eleves";
  var folders = DriveApp.getFoldersByName(folderName);
  if (folders.hasNext()) {
    return folders.next();
  }
  var folder = DriveApp.createFolder(folderName);
  folder.setSharing(DriveApp.Access.ANYONE_WITH_LINK, DriveApp.Permission.VIEW);
  return folder;
}

function doGet() {
  return HtmlService.createTemplateFromFile('Index')
    .evaluate()
    .setTitle("Collecte FEV - CNIVE 2026")
    .addMetaTag('viewport', 'width=device-width, initial-scale=1')
    .setXFrameOptionsMode(HtmlService.XFrameOptionsMode.ALLOWALL);
}

function padZero5_(num) {
  var s = String(num);
  while (s.length < 5) {
    s = "0" + s;
  }
  return s;
}

function savePupilFromMobile(data) {
  try {
    var ss = SpreadsheetApp.getActiveSpreadsheet();
    var sheet = ss.getSheetByName(data.school);
    if (!sheet) {
      return { success: false, message: "École non reconnue : " + data.school };
    }

    var certStatus = data.birth_certificate_status || "Avec extrait de naissance";
    var birthDateValue = (data.birth_date && String(data.birth_date).trim() !== "")
      ? data.birth_date
      : (certStatus.toLowerCase().indexOf("sans") > -1 ? "Sans extrait" : "");

    var photoUrl = "N/A";
    if (data.photoData && data.photoName) {
      var folder = getOrCreatePhotosFolder();
      var contentType = data.photoData.substring(5, data.photoData.indexOf(';'));
      var bytes = Utilities.base64Decode(data.photoData.split(',')[1]);
      var blob = Utilities.newBlob(bytes, contentType, data.photoName);
      var file = folder.createFile(blob);
      file.setSharing(DriveApp.Access.ANYONE_WITH_LINK, DriveApp.Permission.VIEW);
      photoUrl = file.getUrl();
    }

    // Lecture rapide en bloc des colonnes A (IDs) et B (Noms)
    var maxCheckRows = Math.max(sheet.getLastRow(), 3);
    var colAB = sheet.getRange(3, 1, maxCheckRows - 1, 2).getValues();
    var targetRow = 3 + colAB.length;
    var maxIdNum = 0;

    for (var i = 0; i < colAB.length; i++) {
      var idVal = String(colAB[i][0] || "");
      var m = idVal.match(/(\d+)$/);
      if (m) {
        var num = parseInt(m[1], 10);
        if (num > maxIdNum) maxIdNum = num;
      }
      if (targetRow === 3 + colAB.length && String(colAB[i][1] || "").trim() === "") {
        targetRow = 3 + i;
      }
    }

    var formattedId = "CN-2026-" + padZero5_(maxIdNum + 1);
    var sep = getFormulaSeparator();

    var rowLeft = [
      formattedId,
      String(data.last_name || "").trim().toUpperCase(),
      String(data.first_name || "").trim(),
      data.gender || "F",
      birthDateValue,
      data.grade || "CP",
      data.tutor_phone || "",
      parseInt(data.economic || 10, 10),
      parseInt(data.school_score || 10, 10),
      parseInt(data.health_nutrition || 10, 10),
      parseInt(data.family_social || 10, 10),
      parseInt(data.protection || 10, 10),
      parseInt(data.environmental || 10, 10)
    ];

    sheet.getRange(targetRow, 1, 1, 13).setValues([rowLeft]);

    // Garantir les formules N, O, P meme au-dela de la ligne 1500
    if (sheet.getRange(targetRow, 14).getFormula() === "") {
      sheet.getRange(targetRow, 14, 1, 3).setFormulas([[
        "=SUM(H" + targetRow + ":M" + targetRow + ")",
        "=ROUND(N" + targetRow + "/6" + sep + " 1)",
        '=IF(SUM(H' + targetRow + ':M' + targetRow + ')=0' + sep + ' ""' + sep + ' IF(N' + targetRow + '<=45' + sep + ' "Très faible / faible"' + sep + ' IF(N' + targetRow + '<=75' + sep + ' "Modérée"' + sep + ' IF(N' + targetRow + '<=105' + sep + ' "Élevée"' + sep + ' "Critique"))))'
      ]]);
    }

    // Colonne Q (17) Photo + Colonne R (18) Statut Etat Civil
    sheet.getRange(targetRow, 17, 1, 2).setValues([[photoUrl, certStatus]]);

    return {
      success: true,
      id: formattedId,
      photo: photoUrl,
      birth_certificate_status: certStatus,
      row: targetRow
    };
  } catch (e) {
    return { success: false, message: e.toString() };
  }
}
