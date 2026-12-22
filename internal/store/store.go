package store

import "goclip/internal/domain"

type Store interface {
	Social
	SaveUser(user domain.User) error
	GetUser(id string) (domain.User, error)
	GetUserByName(name string) (domain.User, error)

	SaveVideo(video domain.Video) error
	GetVideo(id string) (domain.Video, error)
	ListPublishedVideos() ([]domain.Video, error)

	SaveInteraction(interaction domain.Interaction) error
	ListInteractionsByUser(userID string) ([]domain.Interaction, error)
}
