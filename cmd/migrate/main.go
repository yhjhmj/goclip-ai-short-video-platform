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
	log.Println("database migration completed")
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
