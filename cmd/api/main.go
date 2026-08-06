package main

import (
	"log"
	"net/http"
	"time"

	"goclip/internal/app"
	"goclip/internal/httpapi"
)

func main() {
	container := app.NewContainer()
	router := httpapi.NewRouter(container)

	server := &http.Server{
		Addr:              ":8080",
		Handler:           router,
		ReadHeaderTimeout: 5 * time.Second,
	}

	log.Println("goclip api listening on http://localhost:8080")
	if err := server.ListenAndServe(); err != nil && err != http.ErrServerClosed {
		log.Fatal(err)
	}
}
