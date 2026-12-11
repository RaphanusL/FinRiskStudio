import type { CaseId, Layer } from "./data"
export type GraphDetail = { title: string; records: [string, string][] }
export interface Party {
  id: string
  name: string
  code: string
  hypothetical?: boolean
  variant?: "default" | "external_affiliate"
  badge?: string
  badgeTone?: "ok" | "warn" | "neutral"
  detail: GraphDetail
}
export interface Link {
  id: string
  from: string
  to: string
  layer: Layer
  title: string
  actionLabel?: string
  routeLabel?: string
  evidence: string
  hypothetical?: boolean
  edgeStyle?: "solid" | "dashed"
}
export const layers: Layer[] = ["资金", "货流", "控制"]
export const colors: Record<Layer, string> = {
  资金: "#27685b",
  货流: "#8a633b",
  控制: "#586c99",
}
const party = (
  id: string,
  name: string,
  code: string,
  holder: string,
  offset: string,
  license: string,
  control: string,
  open: string,
): Party => ({
  id,
  name,
  code,
  detail: {
    title: name,
    records: [
      ["账户法律户名", holder],
      ["银行抵销权", offset],
      ["牌照 / 身份", license],
      ["控制验证态", control],
      ["未决事实", open],
    ],
  },
})
const link = (
  id: string,
  from: string,
  to: string,
  layer: Layer,
  title: string,
  evidence: string,
): Link => ({ id, from, to, layer, title, evidence })
export const graphData: Record<CaseId, { nodes: Party[]; links: Link[] }> = {
  B02: {
    nodes: [
      party(
        "buyer",
        "境外买方",
        "DE-BUY",
        "买方法人名待取证",
        "待核对协议",
        "终端采购商",
        "订单匹配待核",
        "合同与汇款人是否一致",
      ),
      party(
        "seller",
        "境内出口商",
        "CN-EXP",
        "境内金属件出口商（合成）",
        "开户协议未核实",
        "一般贸易出口商",
        "单货一致待核",
        "传感件管制分类待核",
      ),
      party(
        "psp",
        "境内支付主体",
        "CN-PSP",
        "收款账户户名待核",
        "补取开户协议",
        "登记仅含跨境电商",
        "范围不匹配",
        "一般贸易承接资格",
      ),
      party(
        "hk",
        "香港转运节点",
        "HK-TRANS",
        "不适用 · 货运节点",
        "不适用",
        "货运承运方",
        "分类及许可待核",
        "经港传感件许可适用性",
      ),
    ],
    links: [
      link(
        "b2-pay",
        "buyer",
        "seller",
        "资金",
        "拟付货款",
        "买卖双方商业付款方向；汇路与适格承接主体待确认。",
      ),
      link(
        "b2-goods",
        "seller",
        "buyer",
        "货流",
        "直航普货",
        "普通金属件约占 80%，海运直发德国。",
      ),
      link(
        "b2-match",
        "buyer",
        "seller",
        "控制",
        "单货匹配",
        "交易双方的订单与出货单需交叉核对。演示关系，尚待验证。",
      ),
      link(
        "b2-route",
        "seller",
        "psp",
        "资金",
        "拟回款路径",
        "业务提出使用 CN-PSP 承接回款，登记范围未覆盖该一般贸易。",
      ),
      link(
        "b2-trans",
        "seller",
        "hk",
        "货流",
        "传感器转运",
        "约 20% 受控光学传感器计划经香港机场。",
      ),
    ],
  },
  B03: {
    nodes: [
      party(
        "a",
        "香港甲行",
        "COR-A",
        "香港收款主体（合成）",
        "开户条款待核",
        "主通道开户行",
        "受代理行收紧影响",
        "在途逐笔清算日期",
      ),
      party(
        "b",
        "香港乙行",
        "COR-B",
        "香港收款主体（合成）",
        "开户条款待核",
        "已验证备用通道开户行",
        "缺生产验证",
        "乙行同品类书面回执",
      ),
      party(
        "u",
        "共同美元代理行",
        "Bank-U",
        "代理行账户资料待核",
        "代理行协议待核",
        "共同上游",
        "两条路线共同依赖",
        "收紧通知适用品类",
      ),
      party(
        "c",
        "欧元通道",
        "COR-C",
        "未知",
        "未知",
        "清算主体待核",
        "待验证",
        "开户账户及上游行均缺失",
      ),
    ],
    links: [
      link("b3-a", "a", "u", "资金", "美元清算", "甲行经 Bank-U 清算。"),
      link("b3-b", "b", "u", "资金", "备用清算", "乙行同样依赖 Bank-U。"),
      link(
        "b3-c",
        "b",
        "u",
        "控制",
        "备用通道验证",
        "乙行尚无电子品类生产验证回执。",
      ),
    ],
  },
  B04: {
    nodes: [
      party(
        "ctrl",
        "穿透核查",
        "CTRL-UBO-01",
        "不适用 · 共享控制",
        "不适用",
        "合规控制",
        "抽检存在缺陷",
        "复测与责任人回执缺失",
      ),
      party(
        "a",
        "电子出口",
        "COR-A",
        "企业户名待核对",
        "待核对开户条款",
        "出口商",
        "共享控制过期",
        "需要复核同类结案",
      ),
      party(
        "b",
        "香港珠宝商",
        "COR-B",
        "对公账户户名待核对",
        "待核对开户条款",
        "DPMS A 类 · 纯对公转账",
        "共享控制过期",
        "4 个样本需重开",
      ),
    ],
    links: [
      link("b4-a", "ctrl", "a", "控制", "共享穿透", "该走廊使用 CTRL-UBO-01。"),
      link(
        "b4-b",
        "ctrl",
        "b",
        "控制",
        "共享穿透",
        "两条走廊共用该项控制，近八个月无核验。",
      ),
    ],
  },
}
