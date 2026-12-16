import {StockValuationReportController} from "@account/components/stock_valuation/controller";
import {patch} from "@web/core/utils/patch";

patch(StockValuationReportController.prototype, {
    async load() {
        // The standard controller builds the kwargs of get_report_values inline:
        // add the per product option to that call only.
        const orm = this.orm;
        this.orm = Object.create(orm, {
            call: {
                value: (model, method, args, kwargs, ...rest) => {
                    const perProduct =
                        model === "account.stock.valuation.report" &&
                        method === "get_report_values" &&
                        this.state.perProduct;
                    return orm.call(
                        model,
                        method,
                        args,
                        perProduct ? {...kwargs, per_product: true} : kwargs,
                        ...rest
                    );
                },
            },
        });
        return super.load(...arguments);
    },

    async loadReportData() {
        const data = await super.loadReportData(...arguments);
        // New key: the stock variation section is rebuilt with every load.
        this.stockVariationKey = (this.stockVariationKey || 0) + 1;
        for (const line of this.data.stock_variation.lines) {
            // Product lines stay open: the user asked for them with the toggle.
            for (const productLine of line.lines || []) {
                if (productLine.product_id) {
                    productLine.method = () => this.openProduct(productLine.product_id);
                }
            }
        }
        return data;
    },

    async togglePerProduct() {
        this.state.perProduct = !this.state.perProduct;
        await this.loadReportData();
    },

    openProduct(productId) {
        return this.actionService.doAction({
            type: "ir.actions.act_window",
            res_model: "product.product",
            res_id: productId,
            views: [[false, "form"]],
            target: "current",
        });
    },
});
