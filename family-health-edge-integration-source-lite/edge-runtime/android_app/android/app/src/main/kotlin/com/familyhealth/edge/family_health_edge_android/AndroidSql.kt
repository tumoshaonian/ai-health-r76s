package com.familyhealth.edge.terminal

import android.content.Context
import android.database.Cursor
import android.database.sqlite.SQLiteDatabase
import android.database.sqlite.SQLiteCursor
import com.familyhealth.edge.core.Sql
import java.util.concurrent.Callable

internal class AndroidSql(context: Context) : Sql {
    private val database = context.getDatabasePath("family-health-board.db").let {
        it.parentFile!!.mkdirs()
        SQLiteDatabase.openOrCreateDatabase(it, null).apply { enableWriteAheadLogging() }
    }
    @Synchronized override fun execute(statement: String, vararg args: Any?): Int {
        database.execSQL(statement, args)
        return 0
    }
    @Synchronized override fun query(statement: String, vararg args: Any?): List<Map<String, Any?>> {
        return database.rawQueryWithFactory({ _, driver, editTable, query ->
            args.forEachIndexed { index, value ->
                when(value) {
                    null -> query.bindNull(index+1)
                    is ByteArray -> query.bindBlob(index+1,value)
                    is Float, is Double -> query.bindDouble(index+1,(value as Number).toDouble())
                    is Number -> query.bindLong(index+1,value.toLong())
                    else -> query.bindString(index+1,value.toString())
                }
            }
            SQLiteCursor(driver,editTable,query)
        },statement,emptyArray(),"").use { cursor ->
            buildList {
                while (cursor.moveToNext()) add(buildMap {
                    for (column in 0 until cursor.columnCount) put(cursor.getColumnName(column), when (cursor.getType(column)) {
                        Cursor.FIELD_TYPE_INTEGER -> cursor.getLong(column)
                        Cursor.FIELD_TYPE_FLOAT -> cursor.getDouble(column)
                        Cursor.FIELD_TYPE_NULL -> null
                        else -> cursor.getString(column)
                    })
                })
            }
        }
    }
    @Synchronized override fun <T> transaction(operation: Callable<T>): T {
        database.beginTransaction()
        return try { operation.call().also { database.setTransactionSuccessful() } } finally { database.endTransaction() }
    }
    @Synchronized override fun close() = database.close()
}
