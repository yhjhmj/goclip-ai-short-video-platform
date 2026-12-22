package main

import (
	"database/sql"
	"errors"
	"log"
	"os"
	"strings"

	"goclip/internal/config"
	"goclip/internal/store"
)

func main() {
	cfg := config.Load()
	if cfg.MySQL.DSN == "" {
		log.Fatal("GOCLIP_MYSQL_DSN is required for migrations")
	}

	db, err := sql.Open("mysql", cfg.MySQL.DSN)
	if err != nil {
		log.Fatal(err)
	}
	defer db.Close()
	if err := store.ConfigureMySQL(db); err != nil {
		log.Fatal(err)
	}

	schemaPath := os.Getenv("GOCLIP_SCHEMA_PATH")
	if schemaPath == "" {
		schemaPath = "deployments/schema.sql"
	}
	schema, err := os.ReadFile(schemaPath)
	if err != nil {
		log.Fatal(err)
	}
	if err := executeStatements(db, string(schema)); err != nil {
		log.Fatal(err)
	}
	if err := ensureVideoMediaColumns(db); err != nil {
		log.Fatal(err)
	}
	log.Println("database migration completed")
}

func ensureVideoMediaColumns(db *sql.DB) error {
	for _, column := range []string{"role", "password_hash"} {
		var count int
		if err := db.QueryRow(`
			SELECT COUNT(*)
			FROM information_schema.columns
			WHERE table_schema = DATABASE() AND table_name = 'users' AND column_name = ?
		`, column).Scan(&count); err != nil {
			return err
		}
		if count == 0 {
			if _, err := db.Exec("ALTER TABLE users ADD COLUMN " + column + " " + userColumnType(column)); err != nil {
				return err
			}
		}
	}
	for _, column := range []string{"media_url", "preview_url"} {
		var count int
		if err := db.QueryRow(`
			SELECT COUNT(*)
			FROM information_schema.columns
			WHERE table_schema = DATABASE() AND table_name = 'videos' AND column_name = ?
		`, column).Scan(&count); err != nil {
			return err
		}
		if count == 0 {
			if _, err := db.Exec("ALTER TABLE videos ADD COLUMN " + column + " VARCHAR(512) NULL"); err != nil {
				return err
			}
		}
	}
	return nil
}

func userColumnType(column string) string {
	switch column {
	case "role":
		return "VARCHAR(32) NOT NULL DEFAULT 'creator'"
	case "password_hash":
		return "VARCHAR(255) NOT NULL DEFAULT ''"
	default:
		return "VARCHAR(255) NULL"
	}
}

func executeStatements(db *sql.DB, schema string) error {
	for _, statement := range strings.Split(schema, ";") {
		statement = strings.TrimSpace(statement)
		if statement == "" {
			continue
		}
		if _, err := db.Exec(statement); err != nil {
			return errors.New("migration failed near: " + firstLine(statement) + ": " + err.Error())
		}
	}
	return nil
}

func firstLine(statement string) string {
	line, _, _ := strings.Cut(statement, "\n")
	return strings.TrimSpace(line)
}
