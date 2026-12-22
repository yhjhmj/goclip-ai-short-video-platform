package services

import (
	"crypto/hmac"
	"crypto/rand"
	"crypto/sha256"
	"encoding/base64"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"strings"
	"time"

	"goclip/internal/domain"
	"goclip/internal/store"
)

type AuthService struct {
	store     store.Store
	jwtSecret []byte
}

func NewAuthService(store store.Store, jwtSecret string) *AuthService {
	return &AuthService{store: store, jwtSecret: []byte(jwtSecret)}
}

type RegisterInput struct {
	Name     string
	Password string
	Role     string
}

type LoginResult struct {
	Token string      `json:"token"`
	User  domain.User `json:"user"`
}

type Claims struct {
	Subject   string `json:"sub"`
	Name      string `json:"name"`
	Role      string `json:"role"`
	IssuedAt  int64  `json:"iat"`
	ExpiresAt int64  `json:"exp"`
}

func (s *AuthService) Register(input RegisterInput) (domain.User, error) {
	name := strings.TrimSpace(input.Name)
	if name == "" {
		return domain.User{}, errors.New("name is required")
	}
	if input.Password == "" {
		return domain.User{}, errors.New("password is required")
	}
	if input.Role == "" {
		input.Role = "creator"
	}
	if _, err := s.store.GetUserByName(name); err == nil {
		return domain.User{}, errors.New("user already exists")
	}
	hash, err := hashPassword(input.Password)
	if err != nil {
		return domain.User{}, err
	}
	user := domain.User{
		ID:           newID("user"),
		Name:         name,
		Role:         input.Role,
		PasswordHash: hash,
		CreatedAt:    time.Now(),
	}
	if err := s.store.SaveUser(user); err != nil {
		return domain.User{}, err
	}
	return user, nil
}

func (s *AuthService) Login(name, password string) (LoginResult, error) {
	user, err := s.store.GetUserByName(strings.TrimSpace(name))
	if err != nil {
		return LoginResult{}, ErrUnauthorized
	}
	if err := verifyPassword(user.PasswordHash, password); err != nil {
		return LoginResult{}, ErrUnauthorized
	}
	token, err := s.signToken(user)
	if err != nil {
		return LoginResult{}, err
	}
	return LoginResult{Token: token, User: user}, nil
}

func (s *AuthService) Verify(token string) (Claims, error) {
	if token == "" {
		return Claims{}, errors.New("missing token")
	}
	parts := strings.Split(token, ".")
	if len(parts) != 3 {
		return Claims{}, errors.New("invalid token")
	}
	signed := parts[0] + "." + parts[1]
	mac := hmac.New(sha256.New, s.jwtSecret)
	_, _ = mac.Write([]byte(signed))
	expected := base64.RawURLEncoding.EncodeToString(mac.Sum(nil))
	if !hmac.Equal([]byte(expected), []byte(parts[2])) {
		return Claims{}, errors.New("invalid token signature")
	}
	payload, err := base64.RawURLEncoding.DecodeString(parts[1])
	if err != nil {
		return Claims{}, err
	}
	var claims Claims
	if err := json.Unmarshal(payload, &claims); err != nil {
		return Claims{}, err
	}
	if time.Now().Unix() > claims.ExpiresAt {
		return Claims{}, errors.New("token expired")
	}
	return claims, nil
}

func (s *AuthService) signToken(user domain.User) (string, error) {
	header := base64.RawURLEncoding.EncodeToString([]byte(`{"alg":"HS256","typ":"JWT"}`))
	claims := Claims{
		Subject:   user.ID,
		Name:      user.Name,
		Role:      user.Role,
		IssuedAt:  time.Now().Unix(),
		ExpiresAt: time.Now().Add(7 * 24 * time.Hour).Unix(),
	}
	payloadBytes, err := json.Marshal(claims)
	if err != nil {
		return "", err
	}
	payload := base64.RawURLEncoding.EncodeToString(payloadBytes)
	mac := hmac.New(sha256.New, s.jwtSecret)
	signed := header + "." + payload
	_, _ = mac.Write([]byte(signed))
	signature := base64.RawURLEncoding.EncodeToString(mac.Sum(nil))
	return signed + "." + signature, nil
}

func hashPassword(password string) (string, error) {
	salt := make([]byte, 16)
	if _, err := rand.Read(salt); err != nil {
		return "", err
	}
	sum := sha256.Sum256(append(salt, []byte(password)...))
	return hex.EncodeToString(salt) + ":" + hex.EncodeToString(sum[:]), nil
}

func verifyPassword(stored, password string) error {
	parts := strings.Split(stored, ":")
	if len(parts) != 2 {
		return errors.New("invalid password hash")
	}
	salt, err := hex.DecodeString(parts[0])
	if err != nil {
		return err
	}
	sum := sha256.Sum256(append(salt, []byte(password)...))
	if !hmac.Equal([]byte(parts[1]), []byte(hex.EncodeToString(sum[:]))) {
		return errors.New("invalid credentials")
	}
	return nil
}

func ParseBearer(header string) (string, error) {
	if header == "" {
		return "", errors.New("missing authorization header")
	}
	parts := strings.SplitN(header, " ", 2)
	if len(parts) != 2 || !strings.EqualFold(parts[0], "Bearer") {
		return "", errors.New("invalid authorization header")
	}
	token := strings.TrimSpace(parts[1])
	if token == "" {
		return "", errors.New("missing bearer token")
	}
	return token, nil
}

func UserFromClaims(claims Claims) domain.User {
	return domain.User{
		ID:   claims.Subject,
		Name: claims.Name,
		Role: claims.Role,
	}
}

var ErrUnauthorized = errors.New("unauthorized")
var ErrForbidden = errors.New("forbidden")

func (c Claims) String() string {
	return fmt.Sprintf("%s:%s", c.Subject, c.Role)
}
