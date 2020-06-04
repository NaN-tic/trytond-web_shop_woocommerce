# The COPYRIGHT file at the top level of this repository contains the full
# copyright notices and license terms.
from woocommerce import API

from trytond.i18n import lazy_gettext
from trytond.model import ModelSQL, Unique, fields
from trytond.pyson import Eval
from trytond.pool import PoolMeta, Pool
from trytond.tools import grouped_slice
from trytond.transaction import Transaction


class ShopWooCommerceId(ModelSQL):
    "Web Shop WooCommerce ID"
    __name__ = 'web.shop.woocommerce_id'

    record = fields.Reference("Record", 'get_records', required=True)
    shop = fields.Many2One('web.shop', "Web Shop", required=True, select=True)
    woocommerce_id = fields.Integer("WooCommerce ID", required=True)

    @classmethod
    def __setup__(cls):
        super().__setup__()
        t = cls.__table__()
        cls._sql_constraints = [
            ('record_unique', Unique(t, t.record, t.shop),
                'web_shop_woocommerce.msg_id_record_unique'),
            ]

    @classmethod
    def get_records(cls):
        pool = Pool()
        Model = pool.get('ir.model')
        models = [klass.__name__ for _, klass in pool.iterobject()
            if issubclass(klass, ShopWooCommerceIdMixin)]
        models = Model.search([
                ('model', 'in', models),
                ])
        return [(m.model, m.name) for m in models]


class ShopWooCommerceIdMixin:

    woocommerce_id = fields.Function(
        fields.Integer(
            lazy_gettext('web_shop_woocommerce.msg_woocommerce_id')),
        'get_woocommerce_id',
        setter='set_woocommerce_id',
        searcher='search_woocommerce_id')

    @classmethod
    def get_woocommerce_id(cls, records, name):
        pool = Pool()
        WoocommerceID = pool.get('web.shop.woocommerce_id')
        result = {}.fromkeys(r.id for r in records)
        shop = Transaction().context.get('woocommerce_shop', -1)
        for sub_record in grouped_slice(records):
            for woo_id in WoocommerceID.search([
                        ('shop', '=', shop),
                        ('record', 'in', map(str, records)),
                        ]):
                result[woo_id.record.id] = woo_id.woocommerce_id
        return result

    @classmethod
    def set_woocommerce_id(cls, records, name, value):
        pool = Pool()
        WooCommerceId = pool.get('web.shop.woocommerce_id')

        shop = Transaction().context.get('woocommerce_shop', -1)
        if shop < 0:
            return
        for sub_record in grouped_slice(records):
            woo_ids = WooCommerceId.search([
                        ('shop', '=', shop),
                        ('record', '=', map(str, records)),
                        ])
            if not woo_ids:
                woo_ids = [
                    WooCommerceId(record=r, shop=shop, woocommerce_id=value)
                    for r in records]
                WooCommerceId.save(woo_ids)
            else:
                WooCommerceId.write(woo_ids, {'woocommerce_id': value})

    @classmethod
    def search_woocommerce_id(cls, name, clause):
        # TODO: Implement it
        return ['id', 'in', -1]


class Shop(metaclass=PoolMeta):
    __name__ = 'web.shop'

    woocommerce_url = fields.Char(
        "WooCommerce URL",
        states={
            'required': Eval('type') == 'woocommerce',
            'invisible': Eval('type') != 'woocommerce',
            },
        depends=['type'])
    woocommerce_consumer_key = fields.Char(
        "WooCommerce Consumer Key",
        states={
            'required': Eval('type') == 'woocommerce',
            'invisible': Eval('type') != 'woocommerce',
            },
        depends=['type'])
    woocommerce_consumer_secret = fields.Char(
        "WooCommerce Consumer Secret",
        states={
            'required': Eval('type') == 'woocommerce',
            'invisible': Eval('type') != 'woocommerce',
            },
        depends=['type'])

    @classmethod
    def __setup__(cls):
        super().__setup__()
        cls.type.selection.append(('woocommerce', "WooCommerce"))

    @classmethod
    def view_attributes(cls):
        return super().view_attributes() + [
            ('//page[@id="woocommerce"]', 'states', {
                    'invisible': Eval('type') != 'woocommerce',
                    }),
            ]

    @property
    def to_sync(self):
        result = super().to_sync
        if self.type == 'woocommerce':
            result = True
        return result

    @property
    def woocommerce_api_parameters(self):
        return {
            'url': self.woocommerce_url,
            'consumer_key': self.woocommerce_consumer_key,
            'consumer_secret': self.woocommerce_consumer_secret,
            'timeout': 30,
            }

    def get_woocommerce_api(self):
        return API(**self.woocommerce_api_parameters)

    @classmethod
    def woocommerce_response(cls, request):
        response = request.json()
        if 'message' in response:
            raise Exception(response['message'])
        return response

    def woocommerce_sync_records(self, Model, records, endpoint):
        wcapi = self.get_woocommerce_api()
        to_update = {}
        latter = []

        while records:
            for record in records:
                entity = record.get_woocommerce_entity()
                if entity is None:
                    latter.append(record)
                    continue
                woo_id = record.woocommerce_id
                if not woo_id:
                    response = self.woocommerce_response(
                        wcapi.post(endpoint, entity))
                    record.woocommerce_id = response['id']
                else:
                    to_update[woo_id] = entity
            Model.save(records)
            records = latter
            latter = []

        for woo_id, values in to_update.items():
            woo_values = self.woocommerce_response(
                wcapi.get('%s/%s' % (endpoint, woo_id)))
            to_update = {}
            for key, value in values.items():
                if woo_values.get(key, '') != values.get(key):
                    to_update[key] = value
            if to_update:
                self.woocommerce_response(
                    wcapi.post('%s/%d' % (endpoint, woo_id), to_update))

    def woocommerce_sync_records_batch(self, Model, records, endpoint):
        wcapi = self.get_woocommerce_api()
        to_update = {}
        to_create = []
        latter = []

        while records:
            for record in records:
                entity = record.get_woocommerce_entity()
                if entity is None:
                    latter.append(record)
                    continue
                woo_id = record.woocommerce_id
                if not woo_id:
                    to_create.append(record)
                else:
                    to_update[woo_id] = entity
            response = self.woocommerce_response(
                wcapi.post(
                    '%s/batch' % endpoint, {
                        'create': [
                            r.get_woocommerce_entity() for r in records
                            ],
                        }))
            print(response)
            for value, record in zip(response, records):
                record.woocommerce_id = value['id']
            Model.save(records)
            records = latter
            latter = []

        update_values = []
        for woo_id, values in to_update.items():
            woo_values = self.woocommerce_response(
                wcapi.get('%s/%s' % (endpoint, woo_id)))
            to_update = {}
            for key, value in values.items():
                if woo_values.get(key, '') != values.get(key):
                    to_update[key] = value
            if to_update:
                to_update['id'] = woo_id
                update_values.append(to_update)
        if update_values:
            self.woocommerce_response(
                wcapi.post('%s/batch' % (endpoint), {
                        'update': update_values,
                        }))

    @classmethod
    def woocommerce_update_products(cls, shops=None):
        pool = Pool()
        Product = pool.get('product.product')
        ProductTemplate = pool.get('product.template')
        Category = pool.get('product.category')
        try:
            ProductAttribute = pool.get('product.attribute')
        except KeyError:
            ProductAttribute = None
        if shops is None:
            shops = cls.search([
                    ('type', '=', 'woocommerce'),
                    ])
        cls.lock(shops)
        for shop in shops:
            with Transaction().set_context(woocommerce_shop=shop.id):
                shop.woocommerce_sync_records(
                    Category,
                    shop.get_categories(),
                    'products/categories')
                products, _, _ = shop.get_products()
                shop.woocommerce_sync_records(
                    Product,
                    products,
                    'products')

                # TODO: Manage removed
                shop.products_removed = []
                shop.categories_removed = []

        cls.save(shops)
