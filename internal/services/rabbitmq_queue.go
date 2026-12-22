package services

import (
	"context"
	"encoding/json"
	"errors"
	"time"

	amqp "github.com/rabbitmq/amqp091-go"

	"goclip/internal/domain"
)

type RabbitMQEventQueue struct {
	pending amqp.Delivery
	conn    *amqp.Connection
	ch      *amqp.Channel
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
	if err := ch.Confirm(false); err != nil {
		conn.Close()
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
	confirm, err := q.ch.PublishWithDeferredConfirmWithContext(ctx, "", name, false, false, amqp.Publishing{
		ContentType:  "application/json",
		DeliveryMode: amqp.Persistent,
		Body:         body,
	})
	if err != nil {
		return err
	}
	wait, cancel := context.WithTimeout(ctx, 10*time.Second)
	defer cancel()
	ok, err := confirm.WaitContext(wait)
	if err != nil {
		return err
	}
	if !ok {
		return errors.New("broker rejected event")
	}
	return nil
}

func (q *RabbitMQEventQueue) Consume(ctx context.Context, eventType domain.EventType) (domain.Event, error) {
	name := queueName(eventType)
	if _, err := q.ch.QueueDeclare(name, true, false, false, false, nil); err != nil {
		return domain.Event{}, err
	}
	for {
		if ctx.Err() != nil {
			return domain.Event{}, ctx.Err()
		}
		d, ok, err := q.ch.Get(name, false)
		if err != nil {
			return domain.Event{}, err
		}
		if !ok {
			select {
			case <-ctx.Done():
				return domain.Event{}, ctx.Err()
			case <-time.After(250 * time.Millisecond):
			}
			continue
		}
		event, err := decodeEvent(d.Body)
		if err != nil {
			_ = d.Reject(false)
			return domain.Event{}, err
		}
		q.pending = d
		return event, nil
	}
}

// Each worker owns a queue and processes one delivery at a time.
func (q *RabbitMQEventQueue) finish(ctx context.Context, err error) error {
	d := q.pending
	q.pending = amqp.Delivery{}
	if err != nil {
		return errors.Join(err, d.Nack(false, true))
	}
	return d.Ack(false)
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
func (q *RabbitMQEventQueue) dead(ctx context.Context) error {
	name := "goclip.video_uploaded.dead"
	if _, err := q.ch.QueueDeclare(name, true, false, false, false, nil); err != nil {
		return err
	}
	c, err := q.ch.PublishWithDeferredConfirmWithContext(ctx, "", name, false, false, amqp.Publishing{ContentType: "application/json", DeliveryMode: amqp.Persistent, Body: q.pending.Body})
	if err != nil {
		return err
	}
	ctx, cancel := context.WithTimeout(ctx, 10*time.Second)
	defer cancel()
	ok, err := c.WaitContext(ctx)
	if err != nil {
		return err
	}
	if !ok {
		return errors.New("dead letter unconfirmed")
	}
	return nil
}
