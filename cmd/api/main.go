package main

import (
	"log"
	"net/http"
	"time"

	"goclip/internal/app"
	"goclip/internal/httpapi"
)

func main() {
	container, err := app.NewContainer()
	if err != nil {
		log.Fatal(err)
	}
	defer container.Close()

	router := httpapi.NewRouter(container)

	server := &http.Server{
		Addr:              container.Config.Server.Addr,
		Handler:           router,
		ReadHeaderTimeout: 5 * time.Second,
	}

	log.Println("goclip api listening on", container.Config.Server.Addr)
	if err := server.ListenAndServe(); err != nil && err != http.ErrServerClosed {
		log.Fatal(err)
	}
}
