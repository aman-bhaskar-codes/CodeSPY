package users

import "example.com/shop/internal/infra"

func Show() {
	load()
	infra.Log("user shown")
}

func load() {}
