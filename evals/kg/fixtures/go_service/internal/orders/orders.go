package orders

import "example.com/shop/internal/infra"

func List() {
	price()
	infra.Log("orders listed")
}

func Create() {
	price()
	infra.Log("order created")
}

func price() {}
