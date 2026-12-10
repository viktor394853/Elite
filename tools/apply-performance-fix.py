from pathlib import Path

root = Path(__file__).resolve().parent.parent
main_path = root / "app/src/main/java/ru/elitcollector/app/MainActivity.kt"
db_path = root / "app/src/main/java/ru/elitcollector/app/OrderDb.kt"
gradle_path = root / "app/build.gradle.kts"

main = main_path.read_text(encoding="utf-8")
main = main.replace("import android.os.Bundle\n", "import android.os.Bundle\nimport android.os.Handler\nimport android.os.Looper\n")
main = main.replace("import java.util.Calendar\n", "import java.util.Calendar\nimport java.util.concurrent.Executors\n")
main = main.replace("    private var visibleCount = 50\n", "    private var visibleCount = 20\n    private val orderLoader = Executors.newSingleThreadExecutor()\n    private val mainHandler = Handler(Looper.getMainLooper())\n    @Volatile private var refreshGeneration = 0\n    private val refreshDebounce = Runnable { loadOrdersNow() }\n")
main = main.replace(
    "    private fun showHome() {\n        showingOrders = false\n",
    "    override fun onDestroy() {\n        refreshGeneration++\n        mainHandler.removeCallbacks(refreshDebounce)\n        orderLoader.shutdownNow()\n        super.onDestroy()\n    }\n\n    private fun showHome() {\n        showingOrders = false\n        refreshGeneration++\n"
)
main = main.replace("visibleCount = 50; showOrders()", "visibleCount = 20; showOrders()")
start = main.index("    private fun refreshOrders() {")
end = main.index("    // Время без даты трактуется", start)
old_function = main[start:end]
render_start = old_function.index("        val tabTitle = when (currentTab) {")
render_body = old_function[render_start:]
last_close = render_body.rfind("    }\n")
if last_close < 0:
    raise RuntimeError("Could not isolate existing order-rendering body")
render_body = render_body[:last_close]
render_body = render_body.replace("when (currentTab)", "when (tab)")
render_body = render_body.replace("currentTab == OrdersTab.", "tab == OrdersTab.")
render_body = render_body.replace("        val shown = selected.take(visibleCount)\n", "")
dollar = chr(36)
old_status = '        status.text = "' + dollar + 'tabTitle · ' + dollar + '{selected.size} заказов · показано ' + dollar + '{shown.size} из ' + dollar + '{selected.size}\\nОбновляется автоматически; история сохраняется."\n'
new_status = '        status.text = "' + dollar + 'tabTitle · ' + dollar + 'totalCount заказов · показано ' + dollar + '{shown.size} из ' + dollar + 'totalCount\\nОбновляется автоматически; история сохраняется."\n'
if old_status not in render_body:
    raise RuntimeError("Could not find order count status line")
render_body = render_body.replace(old_status, new_status)
render_body = render_body.replace("selected.size > visibleCount", "totalCount > visibleCount")
render_body = render_body.replace("visibleCount += 50", "visibleCount += 20")
new_function = '''    private fun refreshOrders() {
        if (!showingOrders || !::status.isInitialized) return
        // Coalesce bursts of database broadcasts instead of queueing hundreds of full refreshes.
        refreshGeneration++
        while (root.childCount > 2) root.removeViewAt(2)
        status.text = "Обновляю список заказов…"
        mainHandler.removeCallbacks(refreshDebounce)
        mainHandler.postDelayed(refreshDebounce, 250L)
    }

    private fun loadOrdersNow() {
        if (!showingOrders || !::status.isInitialized || isFinishing) return
        val requestedTab = currentTab
        val requestedCount = visibleCount
        val generation = refreshGeneration
        orderLoader.execute {
            if (generation != refreshGeneration) return@execute
            val all = db.allOrders()
            val now = System.currentTimeMillis()
            val selected = when (requestedTab) {
                OrdersTab.ACTIVE -> all.filter { it.isActive && minutesUntil(it.scheduledAt, now)?.let { mins -> mins > 60 } != true }
                OrdersTab.PREORDERS -> all.filter { it.isActive && minutesUntil(it.scheduledAt, now)?.let { mins -> mins > 60 } == true }
                OrdersTab.NOT_FOR_ACCOUNT -> all.filter { it.accountStatus == "Не предназначен аккаунту" }
                OrdersTab.ARCHIVE -> all.filter { !it.isActive }
            }
            val shown = selected.take(requestedCount)
            mainHandler.post {
                if (generation != refreshGeneration || !showingOrders || isFinishing) return@post
                renderOrders(requestedTab, shown, selected.size)
            }
        }
    }

    private fun renderOrders(tab: OrdersTab, shown: List<StoredOrder>, totalCount: Int) {
'''
main = main[:start] + new_function + render_body + "    }\n\n" + main[end:]
main_path.write_text(main, encoding="utf-8")

db = db_path.read_text(encoding="utf-8")
db = db.replace("    fun allOrders(): List<StoredOrder> {", "    @Synchronized fun allOrders(): List<StoredOrder> {")
old = '''    val result = mutableListOf<StoredOrder>()
    for (order in input.sortedBy { it.firstSeen }) {
        val candidates = result.indices.filter { compatible(result[it], order) }
'''
new = '''    val result = mutableListOf<StoredOrder>()
    // A match must share pickup and price; bucket candidates instead of scanning all prior orders.
    val buckets = HashMap<String, MutableList<Int>>()
    for (order in input.sortedBy { it.firstSeen }) {
        val key = norm(order.pickup) + "|" + order.price
        val bucket = buckets.getOrPut(key) { mutableListOf() }
        val candidates = bucket.filter { compatible(result[it], order) }
'''
if old not in db:
    raise RuntimeError("Could not find duplicate scan to optimize")
db = db.replace(old, new)
db = db.replace("        if (match == null) {\n            result += order\n        } else {", "        if (match == null) {\n            result += order\n            bucket += result.lastIndex\n        } else {")
db_path.write_text(db, encoding="utf-8")

gradle = gradle_path.read_text(encoding="utf-8")
gradle = gradle.replace("versionCode = 16", "versionCode = 17").replace('versionName = "0.4.4"', 'versionName = "0.4.5"')
gradle_path.write_text(gradle, encoding="utf-8")
