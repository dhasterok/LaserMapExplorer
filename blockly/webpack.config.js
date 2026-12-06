const path = require('path');
const fs = require('fs');

/** Copy Blockly's icons and sounds next to the bundle (see `media` in src/app.js). */
class CopyBlocklyMedia {
  apply(compiler) {
    compiler.hooks.afterEmit.tap('CopyBlocklyMedia', () => {
      fs.cpSync(
        path.resolve(__dirname, 'node_modules/blockly/media'),
        path.resolve(__dirname, 'dist/media'),
        { recursive: true },
      );
    });
  }
}

module.exports = {
  entry: './src/app.js',
  output: {
    filename: 'bundle.js',
    path: path.resolve(__dirname, 'dist'),
  },
  module: {
    rules: [
      {
        test: /\.js$/,
        exclude: /node_modules/,
        use: {
          loader: 'babel-loader',
          options: {
            presets: ['@babel/preset-env']
          }
        }
      },
      {
        test: /\.css$/,
        use: ['style-loader', 'css-loader'],
      },
      {
        test: /\.woff(2)?(\?v=[0-9]\.[0-9]\.[0-9])?$/,
        use: {
          loader: 'url-loader',
          options: {
            limit: 10000,
            mimetype: 'application/font-woff',
          },
        },
      },
      {
        test: /\.(ttf|eot|svg)(\?v=[0-9]\.[0-9]\.[0-9])?$/,
        use: 'file-loader',
      },
    ],
  },
  plugins: [new CopyBlocklyMedia()],
  mode: 'development',
};
