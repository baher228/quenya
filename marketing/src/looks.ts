import pieceData from "./pieces.json";

type SetKey = "quiet" | "gorp" | "techno" | "graphic" | "people";
type Piece = {
  src: string;
  w: number;
  h: number;
  brand: string;
  title: string;
  price: number;
  shop: string;
  category: string;
  condition: string;
};
type PieceSet = { brief: string; items: Piece[] };

const pieceSets = pieceData as Record<SetKey, PieceSet>;

export type Garment = Pick<Piece, "src" | "title" | "price" | "brand">;

function cutout(piece: Piece, title: string): Garment {
  return { ...piece, title, src: piece.src.replace("/pieces/", "/looks/") };
}

const sunspel = (id: string, title: string, price: number): Garment =>
  ({ src: `/looks/${id}.webp`, brand: "Sunspel", title, price });

// https://www.sunspel.com/products/mens-regular-fit-jean-denim-rinse-wash
const denim = sunspel("p8", "Rinse wash jeans", 135);
// https://www.sunspel.com/products/mens-cotton-drill-trouser-in-loden-green-mtrs3129-gnjj
const olive = sunspel("p14", "Loden drill trousers", 285);
// https://www.sunspel.com/products/mens-textured-wool-trouser-in-truffle-mtrs3116-brgd
const wool = sunspel("p24", "Truffle wool trousers", 320);
// https://www.sunspel.com/products/mens-cotton-twill-5-pocket-trouser-in-black
const black = sunspel("p28", "Black five-pocket trousers", 195);
// https://www.sunspel.com/products/mens-cotton-drill-trouser-in-dark-stone-mtrs3129-whdc
const stone = sunspel("p20", "Stone drill trousers", 171);
// https://www.sunspel.com/products/mens-regular-fit-stretch-chino-navy
const navy = sunspel("navy", "Navy stretch chinos", 105);
// https://www.sunspel.com/products/mens-sunspel-and-walsh-trainer-in-white
const walsh = sunspel("shoe", "Walsh trainers", 159);

// https://www.sunspel.com/products/paraboot-grained-leather-michael-in-black-mftw9472-bkaa
const michael = { ...sunspel("f12", "Michael derby", 425), brand: "Paraboot" };
// https://www.sunspel.com/products/mens-suede-loafer-in-brown-mftw9487-brab
const loafer = sunspel("f1", "Suede loafers", 315);
// https://www.sunspel.com/products/mens-suede-tennis-shoe-in-dark-moss-mftw9459-gnfc
const moss = sunspel("f3", "Moss tennis shoes", 147);
// https://www.sunspel.com/products/mens-moccasin-in-navy-mftw9492-buaa
const moc = sunspel("f10", "Navy moccasins", 275);

const { quiet, gorp, graphic, techno } = pieceSets;
const shell = cutout(gorp.items[0], "Stormbird shell");
const windbreaker = cutout(gorp.items[2], "Forecast windbreaker");
const braze = cutout(gorp.items[3], "Braze jacket");
const vest = cutout(gorp.items[1], "Nimbus gilet");
const sage = cutout(gorp.items[5], "Firecrest gilet");
const jacket = cutout(quiet.items[2], "Seersucker jacket");
const blazer = cutout(quiet.items[3], "Truffle wool blazer");
const shirt = cutout(quiet.items[4], "Fine cord shirt");
const polo = cutout(quiet.items[6], "Basketweave polo");
const tee = cutout(quiet.items[0], "Heavyweight jersey tee");
const knit = cutout(quiet.items[5], "Cashmere half zip");
const cedar = cutout(quiet.items[1], "Cedar sweatpants");
const trail = cutout(techno.items[5], "Sorel Horizon GTX");
const grey = cutout(techno.items[1], "Chromed zip hoodie");
const rat = cutout(techno.items[2], "Rat hoodie");
const jet = cutout(techno.items[4], "London hoodie");
const sweat = cutout(techno.items[3], "Perfume sweat");
const skate = cutout(graphic.items[0], "Smooth Sk8 tee");
const peach = cutout(graphic.items[1], "Salmon logo tee");
const camo = cutout(graphic.items[2], "Camo tee");
const gold = cutout(graphic.items[3], "Stand Firm tee");

// Each column cycles through compatible alternatives for one layer.
export const looks = [
  { style: "Gorpcore", name: "Last train from Edale", layers: [[shell, windbreaker], [grey, sweat], [black, olive], [trail, moss]] },
  { style: "Casual", name: "Sunday papers", layers: [[jacket, braze], [polo, tee], [denim, cedar], [walsh, moss]] },
  { style: "Alt", name: "Basement set", layers: [[rat, jet], [camo, skate], [black, denim], [michael, trail]] },
  { style: "Designer", name: "Private view", layers: [[blazer, jacket], [shirt, knit], [wool, navy], [loafer, michael]] },
  { style: "Skate", name: "Southbank, 1998", layers: [[vest, grey], [gold, peach], [olive, denim], [moss, walsh]] },
  { style: "Coastal prep", name: "The ferry to St Mawes", layers: [[sage, jacket], [tee, shirt], [stone, navy], [moc, walsh]] },
];
