from rest_framework.test import APITestCase

from users.models import User

from .models import Order, OrderItem, Product


class OrderTests(APITestCase):
    def setUp(self):
        self.user = User.objects.create_user("kevin", "kevin@example.com", "pass12345")
        self.other = User.objects.create_user("ada", "ada@example.com", "pass12345")
        self.p1 = Product.objects.create(name="Jollof", price_kobo=150000, stock=5)
        self.p2 = Product.objects.create(name="Chicken", price_kobo=250000, stock=2)

    def place_order(self, items):
        return self.client.post("/api/orders/", {"items": items}, format="json")

    def test_order_requires_login(self):
        response = self.place_order([{"product_id": self.p1.id, "quantity": 1}])
        self.assertEqual(response.status_code, 401)

    def test_order_total_and_stock(self):
        self.client.force_authenticate(self.user)
        response = self.place_order([
            {"product_id": self.p1.id, "quantity": 2},
            {"product_id": self.p2.id, "quantity": 1},
        ])
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data["total_kobo"], 550000)
        self.p1.refresh_from_db()
        self.p2.refresh_from_db()
        self.assertEqual(self.p1.stock, 3)
        self.assertEqual(self.p2.stock, 1)

    def test_not_enough_stock_rolls_back_the_whole_order(self):
        self.client.force_authenticate(self.user)
        # p1 is processed first and succeeds; p2 then fails (only 2 in stock)
        response = self.place_order([
            {"product_id": self.p1.id, "quantity": 1},
            {"product_id": self.p2.id, "quantity": 10},
        ])
        self.assertEqual(response.status_code, 400)
        self.p1.refresh_from_db()
        self.assertEqual(self.p1.stock, 5)  # p1's stock change was undone
        self.assertEqual(Order.objects.count(), 0)

    def test_price_change_does_not_alter_old_orders(self):
        self.client.force_authenticate(self.user)
        self.place_order([{"product_id": self.p1.id, "quantity": 1}])
        Product.objects.filter(pk=self.p1.pk).update(price_kobo=999999)
        self.assertEqual(OrderItem.objects.get().unit_price_kobo, 150000)

    def test_duplicate_product_in_one_order_is_rejected(self):
        self.client.force_authenticate(self.user)
        response = self.place_order([
            {"product_id": self.p1.id, "quantity": 1},
            {"product_id": self.p1.id, "quantity": 1},
        ])
        self.assertEqual(response.status_code, 400)

    def test_users_only_see_their_own_orders(self):
        self.client.force_authenticate(self.user)
        self.place_order([{"product_id": self.p1.id, "quantity": 1}])
        self.client.force_authenticate(self.other)
        response = self.client.get("/api/orders/")
        self.assertEqual(response.data["count"], 0)