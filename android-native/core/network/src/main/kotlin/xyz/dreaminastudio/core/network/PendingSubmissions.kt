package xyz.dreaminastudio.core.network

import java.io.File
import java.io.FileOutputStream
import java.io.IOException
import java.nio.file.Files
import java.nio.file.StandardCopyOption
import java.security.MessageDigest
import java.util.Base64
import java.util.UUID

/** One app-scoped journal for paid requests. Call from Dispatchers.IO before sending a POST. */
internal class PendingSubmissions(private val directory: () -> File) {
    data class Attempt(val record: File, val key: String)

    @Synchronized
    fun reserve(scope: String, operation: String, body: String): Attempt {
        // Never persist prompts, reference IDs, account identifiers or credentials.
        val signature = "${scope.length}:$scope${operation.length}:$operation$body"
        val digest = MessageDigest.getInstance("SHA-256").digest(signature.toByteArray())
        val name = Base64.getUrlEncoder().withoutPadding().encodeToString(digest)
        try {
            val root = directory()
            Files.createDirectories(root.toPath())
            val record = root.resolve(name)
            if (!Files.notExists(record.toPath())) {
                val existing = record.readText()
                check(runCatching { UUID.fromString(existing).toString() == existing }.getOrDefault(false)) {
                    "提交记录损坏，请先核对任务历史，避免重复扣费"
                }
                return Attempt(record, existing)
            }

            val key = UUID.randomUUID().toString()
            val temp = File.createTempFile("pending-", ".tmp", root)
            try {
                FileOutputStream(temp).use { stream ->
                    stream.write(key.toByteArray())
                    stream.fd.sync()
                }
                Files.move(temp.toPath(), record.toPath(), StandardCopyOption.ATOMIC_MOVE)
            } finally {
                temp.delete()
            }
            return Attempt(record, key)
        } catch (error: IOException) {
            throw IOException("无法保存提交记录，请检查设备存储空间后重试", error)
        }
    }

    @Synchronized
    fun acknowledge(attempt: Attempt) {
        // A late duplicate response must not clear a newer intentional submission.
        // Leaving the old record on an I/O error makes the next retry conservative.
        try {
            if (attempt.record.readText() == attempt.key) attempt.record.delete()
        } catch (_: IOException) {
            // Already acknowledged, or not currently readable.
        }
    }
}
