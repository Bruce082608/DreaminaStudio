package xyz.dreaminastudio.core.network

import android.content.ContentValues
import android.content.Context
import android.database.sqlite.SQLiteDatabase
import android.database.sqlite.SQLiteOpenHelper
import xyz.dreaminastudio.core.model.AgentRun

// The v1 SQLite primary key is a single TEXT column. Keep it rollback-compatible
// while allowing distinct servers to reuse a run id. Payload ids remain unchanged.
internal fun storedRunId(owner: String, runId: String): String = "${owner.length}:$owner$runId"

interface RunCache {
    fun getRunsForUser(userId: String, limit: Int = 100): List<AgentRun>
    fun upsertRun(userId: String, run: AgentRun)
    fun replaceRunsForUser(userId: String, runs: List<AgentRun>)
    fun deleteRun(userId: String, runId: String): Int
}

/**
 * WAL-mode SQLite cache storing serialized [AgentRun] JSON rows for instant offline startup.
 */
class LocalRunCache(
    context: Context,
    databaseName: String = DATABASE_NAME,
) : SQLiteOpenHelper(context.applicationContext, databaseName, null, DATABASE_VERSION), RunCache {

    override fun onConfigure(db: SQLiteDatabase) {
        super.onConfigure(db)
        db.enableWriteAheadLogging()
    }

    override fun onCreate(db: SQLiteDatabase) {
        db.execSQL(
            """
            CREATE TABLE IF NOT EXISTS $TABLE_AGENT_RUNS (
                $COL_ID TEXT PRIMARY KEY,
                $COL_USER_ID TEXT NOT NULL,
                $COL_UPDATED_AT REAL NOT NULL,
                $COL_PAYLOAD TEXT NOT NULL
            )
            """.trimIndent(),
        )
        db.execSQL(
            """
            CREATE INDEX IF NOT EXISTS idx_agent_runs_user_updated
            ON $TABLE_AGENT_RUNS ($COL_USER_ID, $COL_UPDATED_AT DESC)
            """.trimIndent(),
        )
    }

    override fun onUpgrade(db: SQLiteDatabase, oldVersion: Int, newVersion: Int) {
        db.execSQL("DROP TABLE IF EXISTS $TABLE_AGENT_RUNS")
        onCreate(db)
    }

    @Synchronized
    override fun getRunsForUser(userId: String, limit: Int): List<AgentRun> {
        if (userId.isBlank()) return emptyList()
        val db = readableDatabase
        val results = mutableListOf<AgentRun>()
        db.query(
            TABLE_AGENT_RUNS,
            arrayOf(COL_PAYLOAD),
            "$COL_USER_ID = ?",
            arrayOf(userId),
            null,
            null,
            "$COL_UPDATED_AT DESC",
            limit.coerceAtLeast(1).toString(),
        ).use { cursor ->
            val payloadIdx = cursor.getColumnIndexOrThrow(COL_PAYLOAD)
            while (cursor.moveToNext()) {
                val raw = cursor.getString(payloadIdx)
                runCatching {
                    DreaminaJson.instance.decodeFromString(AgentRun.serializer(), raw)
                }.getOrNull()?.let { results.add(it) }
            }
        }
        return results.sortedByDescending { it.createdAt }
    }

    @Synchronized
    override fun upsertRun(userId: String, run: AgentRun) {
        if (run.id.isBlank()) return
        val db = writableDatabase
        db.beginTransactionNonExclusive()
        try {
            insertOrReplace(db, run, userId)
            db.setTransactionSuccessful()
        } finally {
            db.endTransaction()
        }
    }

    @Synchronized
    override fun replaceRunsForUser(userId: String, runs: List<AgentRun>) {
        if (userId.isBlank()) return
        val db = writableDatabase
        db.beginTransactionNonExclusive()
        try {
            db.delete(TABLE_AGENT_RUNS, "$COL_USER_ID = ?", arrayOf(userId))
            for (run in runs) {
                if (run.id.isNotBlank()) {
                    insertOrReplace(db, run, userId)
                }
            }
            db.setTransactionSuccessful()
        } finally {
            db.endTransaction()
        }
    }

    @Synchronized
    override fun deleteRun(userId: String, runId: String): Int {
        if (runId.isBlank()) return 0
        val db = writableDatabase
        db.beginTransactionNonExclusive()
        try {
            val count = db.delete(TABLE_AGENT_RUNS, "$COL_USER_ID = ? AND $COL_ID = ?", arrayOf(userId, storedRunId(userId, runId)))
            db.setTransactionSuccessful()
            return count
        } finally {
            db.endTransaction()
        }
    }

    @Synchronized
    fun clearForUser(userId: String) {
        if (userId.isBlank()) return
        val db = writableDatabase
        db.beginTransactionNonExclusive()
        try {
            db.delete(TABLE_AGENT_RUNS, "$COL_USER_ID = ?", arrayOf(userId))
            db.setTransactionSuccessful()
        } finally {
            db.endTransaction()
        }
    }

    private fun insertOrReplace(
        db: SQLiteDatabase,
        run: AgentRun,
        userId: String,
    ) {
        val values = ContentValues().apply {
            put(COL_ID, storedRunId(userId, run.id))
            put(COL_USER_ID, userId)
            put(COL_UPDATED_AT, run.updatedAt)
            put(COL_PAYLOAD, DreaminaJson.instance.encodeToString(AgentRun.serializer(), run))
        }
        db.insertWithOnConflict(TABLE_AGENT_RUNS, null, values, SQLiteDatabase.CONFLICT_REPLACE)
    }

    companion object {
        private const val DATABASE_NAME = "dreamina_agent_runs.db"
        private const val DATABASE_VERSION = 1
        private const val TABLE_AGENT_RUNS = "agent_runs"
        private const val COL_ID = "id"
        private const val COL_USER_ID = "user_id"
        private const val COL_UPDATED_AT = "updated_at"
        private const val COL_PAYLOAD = "payload"
    }
}
