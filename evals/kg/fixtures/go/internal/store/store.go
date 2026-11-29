package store

import "fmt"

type Store struct{ items map[string]string }

func New() *Store { // expect: none
	return &Store{items: map[string]string{}} // expect: none
}

func (s *Store) Put(id, v string) {
	s.items[id] = v
	s.audit("put", id) // expect: audit=internal/store/store.go::Store.audit
}

func (s *Store) Get(id string) string {
	return s.items[id]
}

func (s *Store) audit(kind, id string) {
	fmt.Println(kind, id) // expect: Println=external
}
