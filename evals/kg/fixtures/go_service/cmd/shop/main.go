package main

import (
	"example.com/shop/internal/infra"
	"example.com/shop/internal/orders"
	"example.com/shop/internal/users"
	"github.com/gin-gonic/gin"
)

func main() {
	r := gin.Default()
	r.GET("/api/v1/orders", listOrders)
	r.POST("/api/v1/orders", createOrder)
	r.GET("/api/v1/users/:id", showUser)
	r.GET("/health", health)
	r.POST("/hooks/webhook", receiveHook)
	r.Run()
}

func listOrders(c *gin.Context) { orders.List() }

func createOrder(c *gin.Context) { orders.Create() }

func showUser(c *gin.Context) { users.Show() }

func health(c *gin.Context) { infra.Log("ok") }

func receiveHook(c *gin.Context) { infra.Log("hook") }
