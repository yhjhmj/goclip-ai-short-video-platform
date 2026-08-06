package main

import (
	"log"
	"time"

	"goclip/internal/app"
)

func main() {
	_ = app.NewContainer()
	log.Println("goclip worker booted; in this MVP workers run in-process with the API service")
	for {
		time.Sleep(time.Hour)
	}
}
