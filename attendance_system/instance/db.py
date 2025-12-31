import mysql.connector
from mysql.connector import Error

def get_db_connection():
    try:
        conn = mysql.connector.connect(
            host="localhost",
            user="root",
            password="",            # your MySQL password
            database="attendance_system"
        )
        return conn
    except Error as e:
        print("Database connection failed:", e)
        return None
