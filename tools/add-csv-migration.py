from pathlib import Path

root = Path(__file__).resolve().parent.parent
main_path = root / "app/src/main/java/ru/elitcollector/app/MainActivity.kt"
db_path = root / "app/src/main/java/ru/elitcollector/app/OrderDb.kt"
gradle_path = root / "app/build.gradle.kts"
manifest_path = root / "app/src/main/AndroidManifest.xml"

main = main_path.read_text(encoding="utf-8")
main = main.replace("import android.widget.TextView\n", "import android.widget.TextView\nimport android.widget.Toast\n")
on_destroy = '''    override fun onDestroy() {
        refreshGeneration++
        mainHandler.removeCallbacks(refreshDebounce)
        orderLoader.shutdownNow()
        super.onDestroy()
    }
'''
activity_result = '''
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        super.onActivityResult(requestCode, resultCode, data)
        if (requestCode == 4606 && resultCode == Activity.RESULT_OK) {
            val uri = data?.data ?: return
            status.text = "Импортирую историю…"
            orderLoader.execute {
                val imported = try {
                    contentResolver.openInputStream(uri)?.bufferedReader(Charsets.UTF_8)?.use { db.importCsv(it.readText()) } ?: 0
                } catch (_: Exception) { 0 }
                mainHandler.post {
                    if (!isFinishing) {
                        Toast.makeText(this, "Импортировано заказов: $imported", Toast.LENGTH_LONG).show()
                        if (showingOrders) refreshOrders()
                    }
                }
            }
        }
    }
'''
extra = '''
    private fun handleIncomingCsv(incoming: Intent?) {
        if (incoming?.action != Intent.ACTION_SEND) return
        val csv = incoming.getCharSequenceExtra(Intent.EXTRA_TEXT)?.toString() ?: return
        if (!csv.trimStart().startsWith("first_seen,last_seen,source")) return
        status.text = "Импортирую историю…"
        orderLoader.execute {
            val imported = try { db.importCsv(csv) } catch (_: Exception) { 0 }
            mainHandler.post {
                if (!isFinishing) {
                    Toast.makeText(this, "Импортировано заказов: $imported", Toast.LENGTH_LONG).show()
                    currentTab = OrdersTab.ARCHIVE
                    visibleCount = 20
                    showOrders()
                }
            }
        }
    }

    override fun onNewIntent(intent: Intent?) {
        super.onNewIntent(intent)
        setIntent(intent)
        handleIncomingCsv(intent)
    }
'''
if "override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?)" not in main:
    if on_destroy not in main:
        raise RuntimeError("onDestroy block not found in MainActivity")
    main = main.replace(on_destroy, on_destroy + activity_result + extra)
main = main.replace('''        setContentView(root)
        root.requestApplyInsets()
        showHome()
''','''        setContentView(root)
        root.requestApplyInsets()
        showHome()
        handleIncomingCsv(intent)
''')
archive_nav = '''        if (tab == OrdersTab.ARCHIVE) {
            val exportButton = Button(this).apply {
                text = "Экспорт CSV"
                setOnClickListener { shareCsv() }
            }
            bottomNav.addView(exportButton, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))
        }
'''
archive_nav_new = '''        if (tab == OrdersTab.ARCHIVE) {
            val importButton = Button(this).apply {
                text = "Импорт CSV"
                setOnClickListener { chooseCsvImport() }
            }
            bottomNav.addView(importButton, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))
            val exportButton = Button(this).apply {
                text = "Экспорт CSV"
                setOnClickListener { shareCsv() }
            }
            bottomNav.addView(exportButton, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))
        }
'''
if archive_nav in main:
    main = main.replace(archive_nav, archive_nav_new)
choose_csv = '''    private fun chooseCsvImport() {
        val open = Intent(Intent.ACTION_OPEN_DOCUMENT).apply {
            addCategory(Intent.CATEGORY_OPENABLE)
            type = "text/*"
            putExtra(Intent.EXTRA_MIME_TYPES, arrayOf("text/csv", "text/comma-separated-values", "application/vnd.ms-excel", "text/plain"))
        }
        startActivityForResult(open, 4606)
    }

'''
if "private fun chooseCsvImport()" not in main:
    main = main.replace("    private fun shareCsv() {", choose_csv + "    private fun shareCsv() {\n")
main_path.write_text(main, encoding="utf-8")

import_block = '''
    @Synchronized fun importCsv(csv: String): Int {
        val lines = csv.lineSequence().filter { it.isNotBlank() }.toList()
        if (lines.size < 2) return 0
        val headers = parseCsvRow(lines.first()).map { it.trim() }
        val now = System.currentTimeMillis()
        fun timestamp(value: String?): Long = value?.let {
            try { SimpleDateFormat("yyyy-MM-dd HH:mm:ss", Locale.US).parse(it)?.time } catch (_: Exception) { null }
        } ?: now
        val db = writableDatabase
        var imported = 0
        db.beginTransaction()
        try {
            for (line in lines.drop(1)) {
                val fields = parseCsvRow(line)
                if (fields.size != headers.size) continue
                val row = headers.zip(fields).toMap()
                val price = row["price_rub"]?.replace(',', '.')?.toDoubleOrNull() ?: continue
                if (price < 10.0) continue
                fun number(key: String): Double? = row[key]?.takeIf { it.isNotBlank() }?.replace(',', '.')?.toDoubleOrNull()
                val order = ParsedOrder(
                    source = row["source"].orEmpty().ifBlank { "import" },
                    raw = row["raw"].orEmpty(),
                    price = price,
                    distance = number("distance_km"),
                    approachDistance = number("approach_distance_km"),
                    pickup = row["pickup"]?.takeIf { it.isNotBlank() },
                    destination = row["destination"]?.takeIf { it.isNotBlank() },
                    scheduledAt = row["scheduled_at"]?.takeIf { it.isNotBlank() },
                    priority = row["priority"]?.takeIf { it.isNotBlank() },
                    percent = row["percent"]?.takeIf { it.isNotBlank() },
                    accountStatus = row["account_status"].orEmpty().ifBlank { "Не определено" }
                )
                val firstSeen = timestamp(row["first_seen"])
                val lastSeen = timestamp(row["last_seen"])
                val values = ContentValues().apply {
                    put("fingerprint", orderFingerprint(order))
                    put("source", order.source); put("raw", order.raw); put("captured_at", lastSeen)
                    put("price", order.price)
                    order.distance?.let { put("distance", it) }
                    order.approachDistance?.let { put("approach_distance", it) }
                    order.pickup?.let { put("pickup", it) }
                    order.destination?.let { put("destination", it) }
                    order.scheduledAt?.let { put("scheduled_at", it) }
                    order.priority?.let { put("priority", it) }
                    order.percent?.let { put("percent", it) }
                    put("account_status", order.accountStatus)
                    put("first_seen", firstSeen); put("last_seen", lastSeen)
                    put("seen_count", row["seen_count"]?.toIntOrNull()?.coerceAtLeast(1) ?: 1)
                    put("is_active", if (row["is_active"] == "0") 0 else 1)
                }
                if (db.insertWithOnConflict("orders", null, values, SQLiteDatabase.CONFLICT_IGNORE) != -1L) imported++
            }
            db.setTransactionSuccessful()
        } finally { db.endTransaction() }
        if (imported > 0) appContext.sendBroadcast(Intent(ACTION_ORDERS_CHANGED).setPackage(appContext.packageName))
        return imported
    }

    private fun parseCsvRow(line: String): List<String> {
        val fields = mutableListOf<String>()
        val field = StringBuilder()
        var quoted = false
        var index = 0
        while (index < line.length) {
            val char = line[index]
            when {
                char == '"' && quoted && index + 1 < line.length && line[index + 1] == '"' -> { field.append('"'); index++ }
                char == '"' -> quoted = !quoted
                char == ',' && !quoted -> { fields += field.toString(); field.setLength(0) }
                else -> field.append(char)
            }
            index++
        }
        fields += field.toString()
        return fields
    }
'''
db = db_path.read_text(encoding="utf-8")
if "@Synchronized fun importCsv(csv: String)" not in db:
    marker = "    fun exportCsv(): String {"
    if marker not in db:
        raise RuntimeError("CSV export method not found")
    db = db.replace(marker, import_block + "\n" + marker)
db_path.write_text(db, encoding="utf-8")

gradle = gradle_path.read_text(encoding="utf-8")
import re
gradle = re.sub(r'applicationId\\s*=\\s*"[^"]+"', 'applicationId = "ru.elitcollector.app.v046"', gradle)
gradle = re.sub(r"versionCode\\s*=\\s*\\d+", "versionCode = 20", gradle)
gradle = re.sub(r'versionName\\s*=\\s*"[^"]+"', 'versionName = "0.4.8"', gradle)
gradle_path.write_text(gradle, encoding="utf-8")

manifest = manifest_path.read_text(encoding="utf-8").replace('android:label="Элит Сборщик заказов"', 'android:label="Элит Сборщик заказов 0.4.7"')
launcher_filter = '                <category android:name="android.intent.category.LAUNCHER" />\n            </intent-filter>\n'
share_filter = '                <category android:name="android.intent.category.LAUNCHER" />\n            </intent-filter>\n        <intent-filter>\n            <action android:name="android.intent.action.SEND" />\n            <category android:name="android.intent.category.DEFAULT" />\n            <data android:mimeType="text/*" />\n        </intent-filter>\n'
if "android.intent.action.SEND" not in manifest:
    manifest = manifest.replace(launcher_filter, share_filter)
manifest_path.write_text(manifest, encoding="utf-8")
