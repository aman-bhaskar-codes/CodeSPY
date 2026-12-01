package pricing

func Total(items []int) int {
	sum := 0
	for _, x := range items {
		sum += apply(x) // expect: apply=internal/pricing/pricing.go::apply
	}
	return sum
}

func apply(x int) int {
	return x * 2
}
