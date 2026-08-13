package services

import (
	"context"
	"encoding/json"
	"errors"

	amqp "github.com/rabbitmq/amqp091-go"

	"goclip/internal/domain"
)

type RabbitMQEventQueue struct {
	conn *amqp.Connection
	ch   *amqp.Channel
}

func NewRabbitMQEventQueue(url string) (*RabbitMQEventQueue, error) {
	conn, err := amqp.Dial(url)
	if err != nil {
		return nil, err
	}
	ch, err := conn.Channel()
	if err != nil {
		_ = conn.Close()
		return nil, err
	}
	return &RabbitMQEventQueue{conn: conn, ch: ch}, nil
}

func (q *RabbitMQEventQueue) Publish(ctx context.Context, event domain.Event) error {
	name := queueName(event.Type)
	if _, err := q.ch.QueueDeclare(name, true, false, false, false, nil); err != nil {
		return err
	}
	body, err := encodeEvent(event)
	if err != nil {
		return err
	}
	return q.ch.PublishWithContext(ctx, "", name, false, false, amqp.Publishing{
		ContentType:  "application/json",
		DeliveryMode: amqp.Persistent,
		Body:         body,
	})
}

func (q *RabbitMQEventQueue) Consume(ctx context.Context, eventType domain.EventType) (domain.Event, error) {
	name := queueName(eventType)
	if _, err := q.ch.QueueDeclare(name, true, false, false, false, nil); err != nil {
		return domain.Event{}, err
	}
	deliveries, err := q.ch.Consume(name, "", false, false, false, false, nil)
	if err != nil {
		return domain.Event{}, err
	}
	select {
	case delivery := <-deliveries:
		event, err := decodeEvent(delivery.Body)
		if err != nil {
			_ = delivery.Nack(false, false)
			return domain.Event{}, err
		}
		if err := delivery.Ack(false); err != nil {
			return domain.Event{}, err
		}
		return event, nil
	case <-ctx.Done():
		return domain.Event{}, ctx.Err()
	}
}

func (q *RabbitMQEventQueue) Close() error {
	errCh := q.ch.Close()
	errConn := q.conn.Close()
	if errCh != nil {
		return errCh
	}
	return errConn
}

func queueName(eventType domain.EventType) string {
	return "goclip." + string(eventType)
}

type queuedEvent struct {
	Type    domain.EventType       `json:"type"`
	Payload map[string]interface{} `json:"payload"`
}

func encodeEvent(event domain.Event) ([]byte, error) {
	payload := map[string]interface{}{}
	switch event.Type {
	case domain.EventVideoUploaded:
		value, ok := event.Payload.(domain.VideoUploadedPayload)
		if !ok {
			return nil, errors.New("invalid video_uploaded payload")
		}
		payload["video_id"] = value.VideoID
	default:
		return nil, errors.New("unsupported event type")
	}
	return json.Marshal(queuedEvent{Type: event.Type, Payload: payload})
}

func decodeEvent(body []byte) (domain.Event, error) {
	var event queuedEvent
	if err := json.Unmarshal(body, &event); err != nil {
		return domain.Event{}, err
	}
	switch event.Type {
	case domain.EventVideoUploaded:
		videoID, _ := event.Payload["video_id"].(string)
		if videoID == "" {
			return domain.Event{}, errors.New("missing video_id")
		}
		return domain.Event{Type: event.Type, Payload: domain.VideoUploadedPayload{VideoID: videoID}}, nil
	default:
		return domain.Event{}, errors.New("unsupported event type")
	}
}
