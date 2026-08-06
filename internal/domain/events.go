package domain

type EventType string

const (
	EventVideoUploaded   EventType = "video_uploaded"
	EventVideoPublished  EventType = "video_published"
	EventInteractionMade EventType = "interaction_made"
)

type Event struct {
	Type    EventType
	Payload any
}

type VideoUploadedPayload struct {
	VideoID string
}

type VideoPublishedPayload struct {
	VideoID string
}

type InteractionPayload struct {
	Interaction Interaction
}
